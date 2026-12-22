"""Setup flow tests."""

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.danfoss_eco import config_flow as f

ADDRESS = "00:04:2F:00:00:01"


def info(flags: int = 0) -> SimpleNamespace:
    return SimpleNamespace(
        address=ADDRESS, name=f"{flags};0:04:2F:00:00:01;eTRV", rssi=-60
    )


def make_flow(tmp_path) -> f.DanfossEcoConfigFlow:
    flow = f.DanfossEcoConfigFlow()
    flow.hass = HomeAssistant(str(tmp_path))
    flow.flow_id, flow.handler, flow.context = "flow", "danfoss_eco", {"source": "user"}
    flow._address = ADDRESS
    flow._async_current_ids = lambda include_ignore=True: set()
    return flow


def test_searches_when_nothing_was_heard(tmp_path) -> None:
    async def main() -> None:
        flow = make_flow(tmp_path)
        heard: list[SimpleNamespace] = []
        announced = asyncio.Event()

        async def wait(hass, matches, *args) -> None:
            await announced.wait()
            assert matches(info())
            assert not matches(SimpleNamespace(name="Speaker", address="AA"))

        with (
            patch.object(
                f.bluetooth, "async_discovered_service_info", lambda *a, **k: heard
            ),
            patch.object(f.bluetooth, "async_process_advertisements", wait),
        ):
            result = await flow.async_step_user()
            assert result["type"] is FlowResultType.SHOW_PROGRESS
            assert result["step_id"] == "search"
            heard.append(info())
            announced.set()
            await flow._task
            result = await flow.async_step_search()
            assert result["type"] is FlowResultType.SHOW_PROGRESS_DONE
            assert result["step_id"] == "user"
            result = await flow.async_step_user()
            assert result["type"] is FlowResultType.FORM

    asyncio.run(main())


def test_search_gives_up(tmp_path) -> None:
    async def main() -> None:
        flow = make_flow(tmp_path)
        with patch.object(
            f.bluetooth, "async_process_advertisements", side_effect=TimeoutError
        ):
            # The search fails at once, so there is no progress to show.
            result = await flow.async_step_search()
        assert result["step_id"] == "not_found"

    asyncio.run(main())


def test_pairing_asks_for_a_pin_only_when_needed(tmp_path) -> None:
    async def start(flags: int) -> dict:
        flow = make_flow(tmp_path)
        with (
            patch.object(
                f.bluetooth, "async_last_service_info", lambda *a: info(flags)
            ),
            patch.object(flow, "_async_pair", lambda: asyncio.sleep(0)),
        ):
            return await flow.async_step_pair()

    assert asyncio.run(start(0))["type"] is FlowResultType.SHOW_PROGRESS
    result = asyncio.run(start(1))
    assert result["type"] is FlowResultType.FORM
    assert list(result["data_schema"].schema) == ["pin"]
