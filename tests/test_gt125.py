"""Tests of the GT125 library. Run: python3 -m unittest discover -s tests"""

import asyncio
import pathlib
import sys
import unittest
from datetime import datetime
from unittest.mock import patch
from zoneinfo import ZoneInfo

COMPONENT = pathlib.Path(__file__).parents[1] / "custom_components" / "sinope"
# Import the library alone: importing the component needs Home Assistant.
sys.path.insert(0, str(COMPONENT))
sys.path.insert(0, str(pathlib.Path(__file__).parent))

import gt125
from fake_gateway import API_KEY, GATEWAY_ID, FakeGateway, answer
from gt125 import Register, protocol

DEVICE = "2e320100"
OTHER = "5a2c0100"
SETPOINT = Register.SETPOINT


class ProtocolTest(unittest.TestCase):
    def test_crc(self):
        self.assertEqual(protocol.crc8(b"123456789"), 0xF4)
        self.assertEqual(protocol.crc8(protocol.PING_ANSWER), 0)

    def test_frames_match_the_existing_integration(self):
        self.assertEqual(protocol.ping_request()[:-1].hex(), "550002001200")
        self.assertEqual(
            protocol.login_request(GATEWAY_ID, API_KEY)[:-1].hex(),
            "550012001001" + "efcdab8967452301" + API_KEY,
        )
        self.assertEqual(
            protocol.data_request(
                protocol.CMD_WRITE, b"\1\2\3\4", DEVICE, SETPOINT, b"\xd0\x07"
            )[:-1].hex(),
            "55001900440201020304000000000000002e320100070802000002d007",
        )

    def test_split_frame(self):
        ping = protocol.ping_request()
        self.assertEqual(protocol.split_frame(ping[:5]), (None, ping[:5]))
        self.assertEqual(protocol.split_frame(b"\x99" + ping + b"x"), (ping, b"x"))
        bad = ping[:-1] + bytes([ping[-1] ^ 1])
        self.assertEqual(protocol.split_frame(bad + ping), (ping, b""))
        self.assertEqual(protocol.split_frame(b"\x55\x00\xff\xff" + ping), (ping, b""))

    def test_temperatures(self):
        for tenth in range(-400, 401):
            value = tenth / 10
            encoded = protocol.encode_temperature(value)
            self.assertEqual(protocol.decode_temperature(encoded), value)
        with self.assertRaises(gt125.TemperatureFault):
            protocol.decode_temperature(bytes.fromhex("fc7f"))

    def test_time_and_date(self):
        zone = ZoneInfo("America/Toronto")
        winter = datetime(2026, 12, 29, 16, 9, 5, tzinfo=zone)  # a Tuesday
        summer = datetime(2026, 7, 1, 16, 9, 5, tzinfo=zone)
        self.assertEqual(protocol.encode_time(winter), bytes([5, 9, 16]))
        self.assertEqual(protocol.encode_time(summer), bytes([5, 9, 16 + 128]))
        self.assertEqual(protocol.encode_date(winter), bytes([1, 29, 12, 26]))

    def test_ids(self):
        self.assertEqual(
            protocol.normalize_gateway_id("0123 4567-89AB CDEF"), GATEWAY_ID
        )
        with self.assertRaises(gt125.FrameError) as caught:
            protocol.normalize_api_key("secret")
        self.assertNotIn("secret", str(caught.exception))


class ClientTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.gateway = await FakeGateway().__aenter__()
        self.addAsyncCleanup(self.gateway.__aexit__)
        no_delay = patch("gt125.client.RETRY_DELAY", 0)
        no_delay.start()
        self.addCleanup(no_delay.stop)
        self.gateway.registers = {
            (DEVICE, SETPOINT.raw): b"\xd0\x07",
            (OTHER, SETPOINT.raw): b"\x34\x08",
        }

    def client(self, **kwargs):
        kwargs.setdefault("answer_timeout", 1)
        key = kwargs.pop("api_key", API_KEY)
        return gt125.GT125Client(
            "127.0.0.1", GATEWAY_ID, key, self.gateway.port, **kwargs
        )

    async def test_ping(self):
        self.assertTrue(await gt125.ping("127.0.0.1", self.gateway.port))
        port = self.gateway.port
        await self.gateway.__aexit__()
        self.assertFalse(await gt125.ping("127.0.0.1", port, timeout=0.5))

    async def test_pairing(self):
        address = "127.0.0.1", GATEWAY_ID, self.gateway.port
        with self.assertRaises(gt125.PairingRefused):
            await gt125.request_api_key(*address, timeout=0.1, retry_delay=0.02)
        # The button is pushed after the first request was refused.
        pairing = asyncio.create_task(
            gt125.request_api_key(*address, timeout=2, retry_delay=0.02)
        )
        await asyncio.sleep(0.05)
        self.gateway.web_button = True
        self.assertEqual(await pairing, API_KEY)

    async def test_malformed_host(self):
        self.assertFalse(await gt125.ping("192.168..5"))

    async def test_connection_is_tried_again(self):
        self.gateway.refuse = 2
        async with self.client().session() as session:
            self.assertEqual(await session.read(DEVICE, SETPOINT), b"\xd0\x07")
        self.gateway.refuse = 3
        with self.assertRaises(gt125.GatewayUnreachable) as caught:
            async with self.client().session():
                self.fail("logged in")
        self.assertNotIsInstance(caught.exception, gt125.ConnectionLost)
        self.assertEqual(self.gateway.refuse, 0)

    async def test_dropped_connection(self):
        self.gateway.drop.add((DEVICE, SETPOINT.raw))
        with self.assertRaises(gt125.ConnectionLost):
            async with self.client().session() as session:
                await session.write(DEVICE, SETPOINT, b"\x00\x00")
        self.assertEqual(self.gateway.logins, 1)  # A write is never repeated.

    async def test_wrong_key(self):
        with self.assertRaises(gt125.AuthenticationFailed):
            async with self.client(api_key="00" * 8).session():
                self.fail("logged in")

    async def test_read_then_write_in_one_session(self):
        async with self.client().session() as session:
            self.assertEqual(await session.read(DEVICE, SETPOINT), b"\xd0\x07")
            await session.write(DEVICE, SETPOINT, protocol.encode_temperature(19.9))
            value = await session.read(DEVICE, SETPOINT)
        self.assertEqual(protocol.decode_temperature(value), 19.9)
        self.assertEqual(self.gateway.logins, 1)

    async def test_fragmented_frames(self):
        self.gateway.chunk = 3
        async with self.client().session() as session:
            self.assertEqual(await session.read(DEVICE, SETPOINT), b"\xd0\x07")

    async def test_late_answer_and_push_are_not_the_answer(self):
        pushed = []
        device = bytes.fromhex(DEVICE)
        self.gateway.before_answer = [
            answer(b"late", 0x0A, device, register=SETPOINT.raw, value=b"\x01\x01"),
            answer(b"push", 0x0B, device, register=SETPOINT.raw, value=b"\x02\x02"),
        ]
        async with self.client(on_push=pushed.append).session() as session:
            self.assertEqual(await session.read(DEVICE, SETPOINT), b"\xd0\x07")
        self.assertEqual([push.value for push in pushed], [b"\x02\x02"])

    async def test_silent_device_leaves_the_session_usable(self):
        self.gateway.silent.add(DEVICE)
        async with self.client().session() as session:
            with self.assertRaises(gt125.DeviceNotResponding):
                await session.read(DEVICE, SETPOINT)
            self.assertEqual(await session.read(OTHER, SETPOINT), b"\x34\x08")

    async def test_timeout_sends_a_write_only_once(self):
        self.gateway.mute.add(DEVICE)
        async with self.client(answer_timeout=0.1).session() as session:
            with self.assertRaises(gt125.DeviceNotResponding):
                await session.write(DEVICE, SETPOINT, b"\x00\x00")
            self.assertEqual(await session.read(OTHER, SETPOINT), b"\x34\x08")
        writes = [r for r in self.gateway.requests if r[0] == protocol.CMD_WRITE]
        self.assertEqual(len(writes), 1)

    async def test_unknown_device(self):
        async with self.client().session() as session:
            with self.assertRaises(gt125.UnknownDevice):
                await session.read("00000001", SETPOINT)

    async def test_broadcast_report(self):
        async with self.client().session() as session:
            await session.report(Register.TIME, bytes([5, 9, 16]))
        self.assertEqual(self.gateway.requests[0][1], protocol.BROADCAST)

    async def test_wait_for_device(self):
        self.gateway.link_device = DEVICE
        async with self.client().session() as session:
            self.assertEqual(await session.wait_for_device(1), DEVICE)
        self.gateway.link_device = None
        async with self.client().session() as session:
            with self.assertRaises(TimeoutError):
                await session.wait_for_device(0.05)

    async def test_one_connection_at_a_time(self):
        client = self.client()

        async def read():
            async with client.session() as session:
                return await session.read(DEVICE, SETPOINT)

        await asyncio.gather(*(read() for _ in range(5)))
        self.assertEqual(self.gateway.max_connected, 1)


if __name__ == "__main__":
    unittest.main()
