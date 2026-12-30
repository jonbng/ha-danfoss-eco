"""Connection behaviour, with a fake Bluetooth client."""

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from bleak.exc import BleakCharacteristicNotFoundError, BleakError
from homeassistant.core import HomeAssistant
import pytest

from custom_components.danfoss_eco import client as c
from custom_components.danfoss_eco import protocol as p

from .conftest import KEY, make_raw

ADDRESS = "00:04:2F:00:00:01"


class FakeThermostat:
    """Stands in for establish_connection and the client it returns."""

    def __init__(self, *, pairing: bool = False, failures: int = 0) -> None:
        self.raw = make_raw() | ({p.UUID_SECRET_KEY: KEY} if pairing else {})
        self.services = SimpleNamespace(get_characteristic=self.raw.get)
        self.failures = failures
        self.connections = self.open = self.most_open = self.cleared = 0
        self.writes: list[tuple[str, bytes]] = []
        self.connecting = asyncio.Event()
        self.reads: list[str] = []
        self.stale: str | None = None
        self.bad_pin = False
        self.release = asyncio.Event()
        self.release.set()

    async def connect(self, client_class, device, name, *, max_attempts):
        self.connections += 1
        self.connecting.set()
        await self.release.wait()
        if self.failures:
            self.failures -= 1
            raise BleakError("no answer")
        self.open += 1
        self.most_open = max(self.open, self.most_open)
        return self

    async def disconnect(self) -> None:
        self.open -= 1

    @property
    def is_connected(self) -> bool:
        return self.open > 0

    async def clear_cache(self) -> None:
        self.cleared += 1
        self.stale = None

    async def read_gatt_char(self, uuid: str) -> bytes:
        await asyncio.sleep(0)
        assert self.writes[0][0] == p.UUID_PIN
        if uuid == self.stale:
            raise BleakCharacteristicNotFoundError(uuid)
        self.reads.append(uuid)
        return self.raw[uuid]

    async def write_gatt_char(self, uuid: str, value: bytes, *, response: bool) -> None:
        assert response
        self.writes.append((uuid, value))
        if uuid == p.UUID_PIN and self.bad_pin:
            raise BleakError("refused")
        if uuid != p.UUID_PIN:
            self.raw[uuid] = value


async def run(
    device: FakeThermostat, tmp_path, scenario, present: bool = True, flags: int = 0
) -> None:
    hass = HomeAssistant(str(tmp_path))
    with (
        patch.object(c, "establish_connection", device.connect),
        patch.object(c, "RETRY_DELAY", 0),
        patch.object(c, "LINGER_SECONDS", 0.05),
        patch.object(
            c.bluetooth,
            "async_ble_device_from_address",
            lambda *a, **k: object() if present else None,
        ),
        patch.object(
            c.bluetooth,
            "async_last_service_info",
            lambda *a: SimpleNamespace(
                name=f"{flags};0:04:2F:00:00:01;eTRV", source="adapter"
            ),
        ),
    ):
        client = c.EcoClient(hass, ADDRESS, 1234)
        await scenario(client)
        await client.async_close()
    assert device.open == 0, "a connection was left open"


def test_read_uses_one_connection(tmp_path) -> None:
    async def scenario(client: c.EcoClient) -> None:
        state, raw = await client.async_read(KEY)
        assert state.set_point == 20
        assert set(raw) == set(p.STATE_UUIDS)

    async def main() -> None:
        device = FakeThermostat()
        await run(device, tmp_path, scenario)
        assert device.connections == 1
        assert device.writes == [(p.UUID_PIN, (1234).to_bytes(4, "big"))]

    asyncio.run(main())


def test_write_and_confirm_in_one_connection(tmp_path) -> None:
    async def scenario(client: c.EcoClient) -> None:
        state, _ = await client.async_write(KEY, p.Changes(set_point=23))
        assert state.set_point == 23

    async def main() -> None:
        device = FakeThermostat()
        await run(device, tmp_path, scenario)
        assert device.connections == 1

    asyncio.run(main())


@pytest.mark.parametrize(("failures", "works"), [(2, True), (3, False)])
def test_retries(tmp_path, failures: int, works: bool) -> None:
    async def scenario(client: c.EcoClient) -> None:
        if works:
            await client.async_read(KEY)
        else:
            with pytest.raises(c.EcoConnectionError):
                await client.async_read(KEY)

    async def main() -> None:
        device = FakeThermostat(failures=failures)
        await run(device, tmp_path, scenario)
        assert device.connections == 3

    asyncio.run(main())


def test_out_of_range(tmp_path) -> None:
    async def scenario(client: c.EcoClient) -> None:
        with pytest.raises(c.EcoNotSeenError):
            await client.async_read(KEY)

    async def main() -> None:
        with patch.object(
            c.bluetooth, "async_process_advertisements", side_effect=TimeoutError
        ):
            await run(FakeThermostat(), tmp_path, scenario, present=False)

    asyncio.run(main())


def test_disconnects_after_bad_data(tmp_path) -> None:
    async def scenario(client: c.EcoClient) -> None:
        with pytest.raises(p.EcoKeyError):
            await client.async_read(bytes(16))

    async def main() -> None:
        await run(FakeThermostat(), tmp_path, scenario)

    asyncio.run(main())


def test_caller_cancelling_does_not_cancel_the_connection(tmp_path) -> None:
    async def main() -> None:
        device = FakeThermostat()
        device.release.clear()

        async def scenario(client: c.EcoClient) -> None:
            caller = asyncio.create_task(client.async_read(KEY))
            await device.connecting.wait()
            caller.cancel()
            with pytest.raises(asyncio.CancelledError):
                await caller
            device.release.set()
            # The next session waits for the first one to finish.
            await client.async_read(KEY)

        await run(device, tmp_path, scenario)
        assert device.connections == 2
        assert device.most_open == 1

    asyncio.run(main())


def test_pairing(tmp_path) -> None:
    async def scenario(client: c.EcoClient) -> None:
        key, state, _ = await client.async_pair()
        assert key == KEY
        assert state.battery == 52

    asyncio.run(run_pair(tmp_path, True, scenario))


def test_pairing_without_button(tmp_path) -> None:
    async def scenario(client: c.EcoClient) -> None:
        with pytest.raises(c.EcoNotPairingError):
            await client.async_pair()

    asyncio.run(run_pair(tmp_path, False, scenario))


async def run_pair(tmp_path, pairing: bool, scenario) -> None:
    device = FakeThermostat(pairing=pairing)
    await run(device, tmp_path, scenario)
    assert device.cleared == (0 if pairing else 1)


def test_changes_in_a_row_share_a_connection(tmp_path) -> None:
    async def main() -> None:
        device = FakeThermostat()

        async def scenario(client: c.EcoClient) -> None:
            await client.async_write(KEY, p.Changes(set_point=21))
            assert device.open == 1
            await asyncio.sleep(0.03)
            state, _ = await client.async_write(KEY, p.Changes(set_point=22))
            assert state.set_point == 22
            await asyncio.sleep(0.03)
            await client.async_read(KEY)
            assert device.open == 1, "the second change extends the connection"
            assert device.connections == 1
            await asyncio.sleep(0.06)
            assert device.open == 0, "released when nothing happens"

        await run(device, tmp_path, scenario)
        assert [uuid for uuid, _ in device.writes].count(p.UUID_PIN) == 1

    asyncio.run(main())


def test_reconnects_when_the_kept_connection_dropped(tmp_path) -> None:
    async def main() -> None:
        device = FakeThermostat()

        async def scenario(client: c.EcoClient) -> None:
            await client.async_write(KEY, p.Changes(set_point=21))
            device.open = 0
            state, _ = await client.async_write(KEY, p.Changes(set_point=22))
            assert state.set_point == 22

        await run(device, tmp_path, scenario)
        assert device.connections == 2

    asyncio.run(main())


def test_outdated_characteristics_are_forgotten(tmp_path) -> None:
    """Otherwise every later read fails too, until Home Assistant restarts."""

    async def main() -> None:
        device = FakeThermostat()
        device.stale = p.UUID_NAME

        async def scenario(client: c.EcoClient) -> None:
            await client.async_read(KEY)

        await run(device, tmp_path, scenario)
        assert (device.cleared, device.connections) == (1, 2)

    asyncio.run(main())


def test_wrong_pin_is_not_retried(tmp_path) -> None:
    async def main() -> None:
        device = FakeThermostat()
        device.bad_pin = True

        async def scenario(client: c.EcoClient) -> None:
            with pytest.raises(c.EcoPinError):
                await client.async_read(KEY)

        await run(device, tmp_path, scenario, flags=1)
        assert device.connections == 1

    asyncio.run(main())


def test_versions_are_read_once(tmp_path) -> None:
    async def main() -> None:
        device = FakeThermostat()

        async def scenario(client: c.EcoClient) -> None:
            await client.async_read(KEY)
            await client.async_read(KEY)

        await run(device, tmp_path, scenario)
        assert device.reads.count(p.UUID_FIRMWARE) == 1
        assert device.reads.count(p.UUID_BATTERY) == 2

    asyncio.run(main())


def test_schedule_write(tmp_path) -> None:
    async def main() -> None:
        device = FakeThermostat()

        async def scenario(client: c.EcoClient) -> None:
            state, _ = await client.async_write(KEY, p.Changes(home_temperature=22.5))
            assert state.home_temperature == 22.5

        await run(device, tmp_path, scenario)
        assert [uuid for uuid, _ in device.writes] == [p.UUID_PIN, p.UUID_SCHEDULE_1]

    asyncio.run(main())


def test_waits_for_the_first_announcement(tmp_path) -> None:
    """Home Assistant has heard nothing yet when it has just started."""

    async def main() -> None:
        device = FakeThermostat()
        heard = asyncio.Event()

        async def wait_for_advertisement(*args: object) -> None:
            await heard.wait()

        async def scenario(client: c.EcoClient) -> None:
            with (
                patch.object(
                    c.bluetooth, "async_process_advertisements", wait_for_advertisement
                ),
                patch.object(
                    c.bluetooth,
                    "async_ble_device_from_address",
                    lambda *a, **k: object() if heard.is_set() else None,
                ),
            ):
                read = asyncio.create_task(client.async_read(KEY))
                await asyncio.sleep(0.02)
                assert device.connections == 0
                heard.set()
                await read

        await run(device, tmp_path, scenario)
        assert device.connections == 1

    asyncio.run(main())


def test_slow_thermostat_does_not_block_other_adapters(tmp_path) -> None:
    async def main() -> None:
        hass = HomeAssistant(str(tmp_path))
        slow, near, far = (FakeThermostat() for _ in range(3))
        slow.release.clear()
        devices = {"slow": slow, "near": near, "far": far}
        sources = {"slow": "hall", "near": "hall", "far": "attic"}

        async def connect(client_class, device, name, **kwargs):
            return await devices[name].connect(client_class, device, name, **kwargs)

        with (
            patch.object(c, "establish_connection", connect),
            patch.object(
                c.bluetooth, "async_ble_device_from_address", lambda *a, **k: object()
            ),
            patch.object(
                c.bluetooth,
                "async_last_service_info",
                lambda hass, address, _: SimpleNamespace(source=sources[address]),
            ),
        ):
            reads = {}
            for name in devices:
                client = c.EcoClient(hass, name, 0)
                reads[name] = asyncio.create_task(client.async_read(KEY))
                await asyncio.sleep(0)
            await reads["far"]
            assert near.connections == 0, "one at a time on the same adapter"
            slow.release.set()
            await asyncio.gather(*reads.values())

    asyncio.run(main())
