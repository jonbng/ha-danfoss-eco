"""Setup and options."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
import logging
from typing import Any, override

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothScanningMode,
    BluetoothServiceInfoBleak,
)
from homeassistant.config_entries import (
    SOURCE_REAUTH,
    SOURCE_RECONFIGURE,
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_ADDRESS
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import voluptuous as vol

from .client import (
    EcoClient,
    EcoConnectionError,
    EcoNotPairingError,
    EcoPinError,
)
from .const import (
    CONF_PIN,
    CONF_POLL_INTERVAL,
    CONF_SECRET_KEY,
    DEFAULT_PIN,
    DEFAULT_POLL_MINUTES,
    DOMAIN,
    MAX_POLL_MINUTES,
    MIN_POLL_MINUTES,
)
from .coordinator import async_save_state
from .protocol import (
    KEY_LENGTH,
    EcoKeyError,
    EcoProtocolError,
    EcoState,
    is_eco_name,
    is_pairing_name,
    is_pin_required,
)

_LOGGER = logging.getLogger(__name__)

PAIRING_WAIT_SECONDS = 180
SEARCH_SECONDS = 90

_SECRET = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
_PIN = vol.All(vol.Coerce(int), vol.Range(min=0, max=9999))


def _parse_key(value: str) -> bytes | None:
    try:
        key = bytes.fromhex(value)
    except ValueError:
        return None
    return key if len(key) == KEY_LENGTH else None


class DanfossEcoConfigFlow(ConfigFlow, domain=DOMAIN):
    """Find a thermostat, then get its key by pairing or from the user."""

    VERSION = 1

    def __init__(self) -> None:
        """Initialize the flow."""
        self._address = ""
        self._pin = DEFAULT_PIN
        self._key: bytes | None = None
        self._state: EcoState | None = None
        self._raw: dict[str, bytes] = {}
        self._task: asyncio.Task[None] | None = None
        self._errors: dict[str, str] = {}

    @staticmethod
    @callback
    @override
    def async_get_options_flow(config_entry: ConfigEntry) -> DanfossEcoOptionsFlow:
        return DanfossEcoOptionsFlow()

    # --- Choosing the thermostat ---

    @override
    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle a discovered thermostat."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()
        self._address = discovery_info.address
        self.context["title_placeholders"] = {"name": self._default_title}
        return await self.async_step_method()

    @override
    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Let the user pick a thermostat that is in range."""
        if user_input is not None:
            self._address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(self._address, raise_on_progress=False)
            self._abort_if_unique_id_configured()
            return await self.async_step_method()

        found = self._async_found()
        if not found:
            return await self.async_step_search()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({vol.Required(CONF_ADDRESS): vol.In(found)}),
        )

    @callback
    def _async_found(self) -> dict[str, str]:
        """Return the thermostats that are not set up yet, the nearest first."""
        configured = self._async_current_ids(include_ignore=False)
        return {
            info.address: f"{info.address} ({info.rssi} dBm)"
            for info in sorted(
                bluetooth.async_discovered_service_info(self.hass, connectable=True),
                key=lambda info: info.rssi,
                reverse=True,
            )
            if is_eco_name(info.name) and info.address not in configured
        }

    async def async_step_search(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Wait for a thermostat, they only announce themselves now and then."""
        if self._task is None:
            self._task = self.hass.async_create_task(self._async_search())
        if not self._task.done():
            return self.async_show_progress(
                step_id="search", progress_action="search", progress_task=self._task
            )
        task, self._task = self._task, None
        found = task.exception() is None
        return self.async_show_progress_done(
            next_step_id="user" if found else "not_found"
        )

    async def async_step_not_found(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Give up searching."""
        return self.async_abort(reason="no_devices_found")

    async def _async_search(self) -> None:
        configured = self._async_current_ids(include_ignore=False)
        await bluetooth.async_process_advertisements(
            self.hass,
            lambda info: is_eco_name(info.name) and info.address not in configured,
            {"connectable": True},
            BluetoothScanningMode.ACTIVE,
            SEARCH_SECONDS,
        )

    @override
    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle a key that stopped working."""
        self._address = entry_data[CONF_ADDRESS]
        self._pin = entry_data.get(CONF_PIN, DEFAULT_PIN)
        return await self.async_step_method()

    @override
    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Pair again or change the PIN."""
        return await self.async_step_reauth(self._get_reconfigure_entry().data)

    @property
    def _default_title(self) -> str:
        return f"Danfoss Eco {self._address[-5:].replace(':', '')}"

    # --- Getting the key ---

    def _pin_schema(self) -> dict[Any, Any]:
        """Ask for a PIN only if the thermostat announces that it has one."""
        seen = bluetooth.async_last_service_info(self.hass, self._address, True)
        if seen and is_pin_required(seen.name):
            return {vol.Required(CONF_PIN, default=self._pin): _PIN}
        return {}

    async def async_step_method(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose how to get the key."""
        return self.async_show_menu(
            step_id="method",
            menu_options=["pair", "key"],
            description_placeholders={"address": self._address},
        )

    async def async_step_pair(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Read the key from the thermostat after a button press."""
        if user_input is not None:
            self._pin = user_input.get(CONF_PIN, self._pin)
            self._key = None
            return await self.async_step_pairing()
        errors, self._errors = self._errors, {}
        schema = self._pin_schema()
        if not errors and not schema:
            # Nothing to ask, go straight to pressing the button.
            return await self.async_step_pairing()
        return self.async_show_form(
            step_id="pair",
            data_schema=vol.Schema(schema),
            errors=errors,
        )

    async def async_step_key(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Use a key the user already has."""
        errors, self._errors = self._errors, {}
        if user_input is not None:
            self._pin = user_input.get(CONF_PIN, self._pin)
            self._key = _parse_key(user_input[CONF_SECRET_KEY].strip())
            if self._key:
                return await self.async_step_checking()
            errors = {CONF_SECRET_KEY: "invalid_key"}
        return self.async_show_form(
            step_id="key",
            data_schema=vol.Schema(
                {vol.Required(CONF_SECRET_KEY): _SECRET, **self._pin_schema()}
            ),
            errors=errors,
        )

    async def async_step_pairing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show progress while pairing."""
        return self._progress("pairing", "pair")

    async def async_step_checking(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show progress while checking the key."""
        return self._progress("checking", "key")

    @callback
    def _progress(self, step_id: str, back_to: str) -> ConfigFlowResult:
        if self._task is None:
            self._task = self.hass.async_create_task(
                self._async_pair() if step_id == "pairing" else self._async_check()
            )
        if not self._task.done():
            return self.async_show_progress(
                step_id=step_id, progress_action=step_id, progress_task=self._task
            )
        task, self._task = self._task, None
        if error := self._error_for(task.exception()):
            self._errors = {"base": error}
            return self.async_show_progress_done(next_step_id=back_to)
        return self.async_show_progress_done(next_step_id="finish")

    @staticmethod
    def _error_for(err: BaseException | None) -> str | None:
        match err:
            case None:
                return None
            case EcoPinError():
                return "wrong_pin"
            case EcoNotPairingError():
                return "not_pairing"
            case EcoConnectionError():
                return "cannot_connect"
            case EcoKeyError():
                return "wrong_key"
            case EcoProtocolError():
                return "refused"
        _LOGGER.error("Unexpected error during setup", exc_info=err)
        return "unknown"

    async def _async_pair(self) -> None:
        try:
            await bluetooth.async_process_advertisements(
                self.hass,
                lambda info: is_pairing_name(info.name),
                {"address": self._address, "connectable": True},
                BluetoothScanningMode.ACTIVE,
                PAIRING_WAIT_SECONDS,
            )
        except TimeoutError as err:
            raise EcoNotPairingError from err
        client = EcoClient(self.hass, self._address, self._pin)
        try:
            result = await client.async_pair()
        except EcoNotPairingError:
            # The first connection may have used a remembered attribute table.
            result = await client.async_pair()
        self._key, self._state, self._raw = result

    async def _async_check(self) -> None:
        assert self._key is not None
        client = EcoClient(self.hass, self._address, self._pin)
        self._state, self._raw = await client.async_read(self._key)

    @callback
    @override
    def async_remove(self) -> None:
        """Stop waiting when the dialog is closed."""
        if self._task:
            self._task.cancel()

    async def async_step_finish(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save the result."""
        assert self._key is not None and self._state is not None
        await async_save_state(self.hass, self._address, self._raw)
        data = {
            CONF_ADDRESS: self._address,
            CONF_SECRET_KEY: self._key.hex(),
            CONF_PIN: self._pin,
        }
        if self.source == SOURCE_REAUTH:
            return self.async_update_reload_and_abort(
                self._get_reauth_entry(), data=data
            )
        if self.source == SOURCE_RECONFIGURE:
            return self.async_update_reload_and_abort(
                self._get_reconfigure_entry(), data=data
            )
        self._abort_if_unique_id_configured()
        return self.async_create_entry(
            title=self._state.name or self._default_title, data=data
        )


class DanfossEcoOptionsFlow(OptionsFlowWithReload):
    """Change how often the thermostat is read."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options."""
        if user_input is not None:
            return self.async_create_entry(
                data={CONF_POLL_INTERVAL: int(user_input[CONF_POLL_INTERVAL])}
            )
        current = self.config_entry.options.get(
            CONF_POLL_INTERVAL, DEFAULT_POLL_MINUTES
        )
        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_POLL_INTERVAL, default=current): NumberSelector(
                        NumberSelectorConfig(
                            min=MIN_POLL_MINUTES,
                            max=MAX_POLL_MINUTES,
                            step=1,
                            unit_of_measurement="min",
                            mode=NumberSelectorMode.BOX,
                        )
                    )
                }
            ),
        )
