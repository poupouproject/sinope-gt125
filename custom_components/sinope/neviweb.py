"""Read the devices of a Neviweb account.

The API is not documented. What is used here comes from the integration
claudegel/sinope-1 (GPL-3.0). Nothing is ever written to Neviweb.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import TYPE_DIMMER, TYPE_LIGHT, TYPE_LOAD_CONTROLLER, TYPE_THERMOSTAT
from .registers import MAX_LOAD

_LOGGER = logging.getLogger(__name__)

URL = "https://neviweb.com/api"
TIMEOUT = ClientTimeout(total=30)

# The device answered: asking again is of no use.
NOT_SUPPORTED = ("DVCATTRNSPTD", "DVCACTNSPTD")

THERMOSTATS = (10, 20)
LOW_VOLTAGE_THERMOSTAT = 21
DEVICE_TYPES = {
    10: TYPE_THERMOSTAT,
    20: TYPE_THERMOSTAT,
    LOW_VOLTAGE_THERMOSTAT: TYPE_THERMOSTAT,
    102: TYPE_LIGHT,
    112: TYPE_DIMMER,
    120: TYPE_LOAD_CONTROLLER,
}


class NeviwebError(Exception):
    """Neviweb can't be reached or gave an unexpected answer."""


class NeviwebNoAnswer(NeviwebError):
    """A single request failed; the others may still work."""

    def __init__(self, message: str, code: str | None = None) -> None:
        """Keep the code given by Neviweb."""
        super().__init__(message)
        self.code = code


class NeviwebAuthError(NeviwebError):
    """Neviweb refused the email or the password."""


class NeviwebTooManySessions(NeviwebError):
    """Too many sessions are open for this account."""


@dataclass(frozen=True)
class NeviwebDevice:
    """A device of Neviweb that the gateway also reaches locally."""

    neviweb_id: str
    device_id: str
    name: str
    type: str
    load: int | None


def local_id(identifier: object, gateway_id: str) -> str | None:
    """Return the ID used by the gateway, None for a device of another one.

    Neviweb shows 001EC0123456-0000657B-0-0000C412: the first part starts the ID
    of the gateway, and the last one is the local ID with its bytes reversed.
    """
    parts = str(identifier).lower().split("-")
    if len(parts) != 4 or parts[0] != gateway_id[:12]:
        return None
    try:
        raw = bytes.fromhex(parts[3])
    except ValueError:
        return None
    return raw[::-1].hex() if len(raw) == 4 else None


class NeviwebClient:
    """A session on Neviweb. Its aiohttp session must have its own cookies."""

    def __init__(self, session: ClientSession) -> None:
        """Keep the session; nothing is sent yet."""
        self._session = session
        self._headers: dict[str, str] = {}
        self._account: str | None = None
        self.silent: list[str] = []  # Names of the devices that did not answer.

    async def login(self, email: str, password: str) -> None:
        """Open a session. The password is not kept."""
        answer = await self._request(
            "POST",
            "/login",
            json={
                "username": email,
                "password": password,
                "interface": "neviweb",
                "stayConnected": 1,
            },
        )
        try:
            self._headers = {"Session-Id": answer["session"]}
            self._account = str(answer["account"]["id"])
        except (KeyError, TypeError) as err:
            raise NeviwebError("Unexpected answer to the login") from err

    async def devices(self, gateway_id: str) -> list[NeviwebDevice]:
        """Return the devices of a gateway, whatever their location."""
        found = []
        for location in _items(
            await self._request("GET", "/locations", {"account$id": self._account})
        ):
            for item in _items(
                await self._request("GET", "/devices", {"location$id": location["id"]})
            ):
                device_id = local_id(item.get("identifier"), gateway_id)
                if device_id and (device := await self._device(item, device_id)):
                    found.append(device)
        return found

    async def _device(
        self, item: dict[str, Any], device_id: str
    ) -> NeviwebDevice | None:
        neviweb_id = str(item["id"])
        title = str(item.get("name") or "").strip() or device_id
        answer = await self._attributes(neviweb_id, "signature")
        if not answer or not isinstance(signature := answer.get("signature"), dict):
            self.silent.append(title)
            return None
        code = signature.get("type")
        if code not in DEVICE_TYPES:
            _LOGGER.warning("%s has an unknown type: %s", title, code)
            return None
        name = "wattage" if code in THERMOSTATS else "wattageOverride"
        load = None
        if DEVICE_TYPES[code] != TYPE_LOAD_CONTROLLER:  # It measures its own.
            answer = await self._attributes(neviweb_id, name)
            if answer is None:  # Added anyway: the next import completes it.
                self.silent.append(title)
            else:
                load = _load(answer.get(name))
        return NeviwebDevice(
            neviweb_id=neviweb_id,
            device_id=device_id,
            name=title,
            type=DEVICE_TYPES[code],
            load=load,
        )

    async def _attributes(self, neviweb_id: str, name: str) -> dict[str, Any] | None:
        """Return an attribute, {} if the device lacks it, None without an answer."""
        for _ in range(2):  # A device can be busy.
            try:
                answer = await self._request(
                    "GET", f"/device/{neviweb_id}/attribute", {"attributes": name}
                )
            except NeviwebNoAnswer as err:
                _LOGGER.debug("No answer: %s", err)
                if err.code in NOT_SUPPORTED:
                    return {}
            else:
                return answer if isinstance(answer, dict) else {}
        return None

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        json: dict[str, Any] | None = None,
    ) -> Any:
        try:
            async with self._session.request(
                method,
                URL + path,
                params=params,
                json=json,
                headers=self._headers,
                timeout=TIMEOUT,
                allow_redirects=False,
            ) as response:
                if response.status != 200:
                    raise NeviwebNoAnswer(f"Status {response.status} for {path}")
                answer = await response.json(content_type=None)
        except (ClientError, TimeoutError, ValueError) as err:
            # The message of the error itself could show the address or more.
            raise NeviwebNoAnswer(f"{type(err).__name__} for {path}") from err
        if not isinstance(answer, dict) or not (error := answer.get("error")):
            return answer
        code = error.get("code") if isinstance(error, dict) else None
        if code == "USRBADLOGIN":
            raise NeviwebAuthError(code)
        if code == "ACCSESSEXC":
            raise NeviwebTooManySessions(code)
        if code == "USRSESSEXP":
            raise NeviwebError(f"Error {code} for {path}")
        raise NeviwebNoAnswer(f"Error {code} for {path}", code)


def _items(answer: Any) -> list[dict[str, Any]]:
    if not isinstance(answer, list):
        raise NeviwebError("A list was expected")
    return [item for item in answer if isinstance(item, dict) and "id" in item]


def _load(value: Any) -> int | None:
    if isinstance(value, dict):
        value = value.get("value")
    try:
        watts = int(value)
    except (TypeError, ValueError):
        return None
    return watts if 0 < watts <= MAX_LOAD else None
