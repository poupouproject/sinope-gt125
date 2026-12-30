"""A fake GT125 on localhost, for tests without hardware.

It reproduces what the existing integration knows of the gateway. It does not
prove how a real one behaves.
"""

from __future__ import annotations

import asyncio

from gt125 import protocol

GATEWAY_ID = "0123456789abcdef"
API_KEY = "1122334455667788"


def answer(sequence, status, device, *, more=False, register=b"", value=None):
    """Build a data answer frame."""
    data = register + (bytes([len(value)]) + value if value is not None else b"")
    return protocol.build_frame(
        bytes.fromhex("4102"),
        sequence + bytes([status, 0, int(more)]) + device + bytes([len(data)]) + data,
    )


class FakeGateway:
    """Serve one client at a time, like the real gateway."""

    def __init__(self):
        self.registers = {}  # (device hex, register bytes) -> value
        self.silent = set()  # the gateway reports status fc
        self.no_answer = set()  # same, for one (device hex, register bytes)
        self.busy = False  # the queue is full
        self.mute = set()  # nothing at all comes back
        self.refuse = 0  # close this many connections at once
        self.drop = set()  # (device hex, register bytes) that end the connection
        self.drop_except = None  # command that still works for these registers
        self.web_button = False
        self.before_answer = []  # frames sent just before the next answer
        self.link_device = None  # device announced right after login
        self.chunk = None  # split what is sent into chunks of this size
        self.logins = 0
        self.connected = 0
        self.max_connected = 0
        self.requests = []

    async def __aenter__(self):
        self._server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        self.port = self._server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *_):
        self._server.close()

    async def _send(self, writer, data):
        size = self.chunk or len(data)
        for start in range(0, len(data), size):
            writer.write(data[start : start + size])
            await writer.drain()
            if self.chunk:
                await asyncio.sleep(0)

    async def _serve(self, reader, writer):
        if self.refuse:
            self.refuse -= 1
            writer.close()
            return
        self.connected += 1
        self.max_connected = max(self.max_connected, self.connected)
        try:
            buffer = b""
            pinged = False
            while data := await reader.read(1024):
                buffer += data
                while True:
                    frame, buffer = protocol.split_frame(buffer)
                    if frame is None:
                        break
                    pinged |= frame[4:6] == protocol.CMD_PING
                    if frame[4:6] == protocol.CMD_KEY and not pinged:
                        return  # openHAB: a ping must come first
                    target = frame[17:21].hex(), frame[22:26]
                    if target in self.drop and frame[4:6] != self.drop_except:
                        return
                    if reply := self._handle(frame):
                        await self._send(writer, reply)
        except ConnectionError:
            pass
        finally:
            self.connected -= 1
            writer.close()

    def _handle(self, frame):
        command = frame[4:6]
        if command == protocol.CMD_PING:
            return protocol.PING_ANSWER
        if command == protocol.CMD_KEY:
            ok = self.web_button and frame[6:14] == bytes.fromhex(GATEWAY_ID)[::-1]
            key = bytes.fromhex(API_KEY) if ok else bytes(8)
            return protocol.build_frame(bytes.fromhex("0b01"), bytes(3) + key)
        if command == protocol.CMD_LOGIN:
            ok = frame == protocol.login_request(GATEWAY_ID, API_KEY)
            self.logins += ok
            reply = protocol.build_frame(
                protocol.CMD_LOGIN_ANSWER, bytes([0 if ok else 0xFF]) + bytes(9)
            )
            if ok and self.link_device:
                reply += protocol.build_frame(
                    bytes.fromhex("1601"), b"\x00" + bytes.fromhex(self.link_device)
                )
            return reply
        return self._handle_data(command, frame)

    def _handle_data(self, command, frame):
        sequence, device, register = frame[6:10], frame[17:21], frame[22:26]
        self.requests.append((command, device.hex(), register))
        if command == protocol.CMD_REPORT:
            return answer(sequence, 0x01, device)
        if device.hex() in self.mute:
            return b""
        if self.busy and register != protocol.Register.INTENSITY.raw:
            return answer(sequence, 0xFE, device)
        queued = answer(sequence, 0x00, device, more=True)
        key = (device.hex(), register)
        unread = self.no_answer if command == protocol.CMD_READ else set()
        if device.hex() in self.silent or key in unread:
            return queued + answer(sequence, 0xFC, device)
        if key not in self.registers:
            return answer(sequence, 0xFA, device)
        if command == protocol.CMD_WRITE:
            self.registers[key] = frame[27:-1]
            value = None
        else:
            value = self.registers[key]
        extra, self.before_answer = b"".join(self.before_answer), []
        return (
            queued
            + extra
            + answer(sequence, 0x0A, device, register=register, value=value)
        )
