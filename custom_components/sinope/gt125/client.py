"""Asynchronous client for the Sinopé GT125 gateway."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import secrets
from collections.abc import AsyncIterator, Callable

from . import protocol
from .protocol import DataAnswer, Register, Status

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT = 5.0
LOGIN_TIMEOUT = 5.0
# The gateway sometimes refuses a connection, for example while it is busy.
CONNECT_ATTEMPTS = 3
RETRY_DELAY = 2.0
# When a device stays silent, the gateway itself gives up after about 11 s.
ANSWER_TIMEOUT = 15.0


class GT125Error(Exception):
    """Base class for every error of this library."""


class GatewayUnreachable(GT125Error):
    """The gateway can't be reached or dropped the connection."""


class ConnectionLost(GatewayUnreachable):
    """An open connection was dropped; a new one may work."""


class AuthenticationFailed(GT125Error):
    """The gateway refused the ID and API key."""


class PairingRefused(GT125Error):
    """No API key given: WEB button not pushed, or wrong gateway ID."""


class DeviceError(GT125Error):
    """A device request failed."""


class DeviceNotResponding(DeviceError):
    """The device is paired but did not answer."""


class UnknownDevice(DeviceError):
    """The device isn't paired with this gateway."""


class GatewayBusy(DeviceError):
    """The gateway queue is full; retry later."""


class _Connection:
    """One TCP connection that reads whole frames."""

    def __init__(
        self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter
    ) -> None:
        self._reader = reader
        self._writer = writer
        self._buffer = b""

    @classmethod
    async def open(cls, host: str, port: int, timeout: float) -> _Connection:
        try:
            async with asyncio.timeout(timeout):
                return cls(*await asyncio.open_connection(host, port))
        except (OSError, UnicodeError) as err:
            # OSError includes TimeoutError; UnicodeError is a malformed host.
            raise GatewayUnreachable(f"Cannot connect to {host}:{port}") from err

    async def send(self, frame: bytes) -> None:
        try:
            self._writer.write(frame)
            await self._writer.drain()
        except OSError as err:
            raise ConnectionLost("Connection lost while sending") from err

    async def receive(self) -> bytes:
        """Return the next valid frame. Safe to cancel: no byte is lost."""
        while True:
            frame, self._buffer = protocol.split_frame(self._buffer)
            if frame is not None:
                return frame
            try:
                data = await self._reader.read(1024)
            except OSError as err:
                raise ConnectionLost("Connection lost while reading") from err
            if not data:
                raise ConnectionLost("The gateway closed the connection")
            self._buffer += data

    async def close(self) -> None:
        self._writer.close()
        with contextlib.suppress(OSError, TimeoutError):
            async with asyncio.timeout(2):
                await self._writer.wait_closed()


async def _exchange(host: str, port: int, timeout: float, *frames: bytes) -> bytes:
    """Send frames one by one in a connection; return the last answer."""
    connection = await _Connection.open(host, port, CONNECT_TIMEOUT)
    try:
        answer = b""
        async with asyncio.timeout(timeout):
            for frame in frames:
                await connection.send(frame)
                answer = await connection.receive()
        return answer
    except TimeoutError as err:
        raise GatewayUnreachable(f"No answer from {host}:{port}") from err
    finally:
        await connection.close()


async def ping(
    host: str, port: int = protocol.DEFAULT_PORT, timeout: float = 3.0
) -> bool:
    """Return True if a GT125 answers at this address. Needs no login."""
    try:
        answer = await _exchange(host, port, timeout, protocol.ping_request())
    except GatewayUnreachable:
        return False
    return answer == protocol.PING_ANSWER


async def request_api_key(
    host: str,
    gateway_id: str,
    port: int = protocol.DEFAULT_PORT,
    timeout: float = 60.0,
    retry_delay: float = 2.0,
) -> str:
    """Return a new API key once the WEB button is pushed.

    It is not documented whether the gateway holds the request until the push
    or refuses it at once, so wait for an answer and ask again if refused.
    The openHAB binding reports that a ping must come first in the connection.
    """
    request = protocol.key_request(gateway_id)
    try:
        async with asyncio.timeout(timeout):
            while True:
                try:
                    answer = await _exchange(
                        host, port, timeout, protocol.ping_request(), request
                    )
                    if key := protocol.parse_key_answer(answer):
                        return key
                except GatewayUnreachable as err:
                    _LOGGER.debug("Pairing attempt failed: %s", err)
                await asyncio.sleep(retry_delay)
    except TimeoutError as err:
        raise PairingRefused("Push the WEB button and check the gateway ID") from err


class Session:
    """A logged-in connection; get one from GT125Client.session()."""

    def __init__(
        self,
        connection: _Connection,
        answer_timeout: float,
        on_push: Callable[[DataAnswer], None] | None,
    ) -> None:
        """Wrap a connection that is already logged in."""
        self._connection = connection
        self._answer_timeout = answer_timeout
        self._on_push = on_push

    async def read(self, device_id: str, register: Register) -> bytes:
        """Return the raw value of a register."""
        answer = await self._request(protocol.CMD_READ, device_id, register)
        if answer.status != Status.ANSWER or not answer.value:
            raise DeviceError(f"Device {device_id}: no value for {register.name}")
        if (
            answer.register != register.raw
            or answer.device_id != protocol.normalize_device_id(device_id)
        ):
            raise DeviceError(f"Device {device_id}: answer for another request")
        return answer.value

    async def write(self, device_id: str, register: Register, value: bytes) -> None:
        """Write a register. A failed write is never repeated."""
        await self._request(protocol.CMD_WRITE, device_id, register, value)

    async def report(
        self,
        register: Register,
        value: bytes,
        device_id: str = protocol.BROADCAST,
    ) -> None:
        """Send a value, such as the time, to one device or to all of them."""
        await self._request(protocol.CMD_REPORT, device_id, register, value)

    async def wait_for_device(self, timeout: float = 60.0) -> str:
        """Return the ID of the next device whose two buttons are pushed."""
        async with asyncio.timeout(timeout):
            while True:
                frame = await self._connection.receive()
                if device_id := protocol.parse_device_link(frame):
                    return device_id
                self._dispatch_push(protocol.parse_data_answer(frame))

    async def _request(
        self,
        command: bytes,
        device_id: str,
        register: Register,
        value: bytes | None = None,
    ) -> DataAnswer:
        sequence = secrets.token_bytes(4)
        await self._connection.send(
            protocol.data_request(command, sequence, device_id, register, value)
        )
        try:
            async with asyncio.timeout(self._answer_timeout):
                return await self._wait_answer(command, sequence, device_id)
        except TimeoutError as err:
            raise DeviceNotResponding(f"Device {device_id}: no answer") from err

    async def _wait_answer(
        self, command: bytes, sequence: bytes, device_id: str
    ) -> DataAnswer:
        while True:
            answer = protocol.parse_data_answer(await self._connection.receive())
            if answer is None:
                continue
            if answer.status == Status.PUSH:
                self._dispatch_push(answer)
                continue
            if answer.sequence != sequence:
                # Late answer to a request that already timed out.
                _LOGGER.debug("Skipping a late answer from %s", answer.device_id)
                continue
            if answer.status == Status.ANSWER:
                return answer
            if answer.status == Status.REPORT_OK and command == protocol.CMD_REPORT:
                return answer
            if answer.status == Status.QUEUED:
                if answer.more:
                    continue
                raise DeviceError(f"Device {device_id}: request ended with no answer")
            if answer.status == Status.NO_ANSWER:
                raise DeviceNotResponding(f"Device {device_id}: no answer")
            if answer.status == Status.UNKNOWN_DEVICE:
                raise UnknownDevice(f"Device {device_id}: not paired")
            if answer.status == Status.BUFFER_FULL:
                raise GatewayBusy("The gateway queue is full")
            raise DeviceError(f"Device {device_id}: status 0x{answer.status:02x}")

    def _dispatch_push(self, answer: DataAnswer | None) -> None:
        if answer and answer.status == Status.PUSH and self._on_push:
            self._on_push(answer)


class GT125Client:
    """Access to one gateway.

    The gateway handles one connection at a time, so sessions of the same
    client wait for each other. Use a single client per gateway.
    """

    def __init__(
        self,
        host: str,
        gateway_id: str,
        api_key: str,
        port: int = protocol.DEFAULT_PORT,
        *,
        answer_timeout: float = ANSWER_TIMEOUT,
        on_push: Callable[[DataAnswer], None] | None = None,
    ) -> None:
        """Check the credentials' format; nothing is sent yet."""
        self.host = host
        self.port = port
        self._login = protocol.login_request(gateway_id, api_key)
        self._answer_timeout = answer_timeout
        self._on_push = on_push
        self._lock = asyncio.Lock()

    @contextlib.asynccontextmanager
    async def session(self) -> AsyncIterator[Session]:
        """Connect, log in and yield a session for one or more requests.

        Keep it short: every other request waits until it closes. Connecting
        is tried a few times, since nothing has been written yet. Once the
        session is open, a dropped connection raises ConnectionLost.
        """
        async with self._lock:
            connection = await self._connect()
            try:
                yield Session(connection, self._answer_timeout, self._on_push)
            finally:
                await connection.close()

    async def ping(self, host: str) -> bool:
        """Look for the gateway at another address, between two sessions."""
        async with self._lock:
            return await ping(host, self.port)

    async def _connect(self) -> _Connection:
        """Return a logged-in connection."""
        attempt = 1
        while True:
            try:
                return await self._connect_once()
            except GatewayUnreachable as err:
                if attempt >= CONNECT_ATTEMPTS:
                    raise GatewayUnreachable(str(err)) from err
                _LOGGER.debug("Connection attempt %s failed: %s", attempt, err)
            attempt += 1
            await asyncio.sleep(RETRY_DELAY)

    async def _connect_once(self) -> _Connection:
        connection = await _Connection.open(self.host, self.port, CONNECT_TIMEOUT)
        try:
            await self._log_in(connection)
        except BaseException:
            await connection.close()
            raise
        return connection

    async def _log_in(self, connection: _Connection) -> None:
        await connection.send(self._login)
        try:
            async with asyncio.timeout(LOGIN_TIMEOUT):
                while True:
                    frame = await connection.receive()
                    if frame[4:6] == protocol.CMD_LOGIN_ANSWER:
                        break
        except TimeoutError as err:
            raise GatewayUnreachable("No answer to the login") from err
        if frame[6] != 0:
            raise AuthenticationFailed("The gateway refused the ID or the API key")
