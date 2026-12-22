# Danfoss Eco for Home Assistant

Control Danfoss Eco (eTRV) radiator thermostats over Bluetooth. No add-on, MQTT or cloud.
Needs Home Assistant 2026.12 or newer.

## What you get

| Feature of the thermostat | In Home Assistant |
|---|---|
| Temperature, manual and schedule mode | Climate entity: heat and auto |
| Vacation | Away preset to start now, `set_vacation` and `cancel_vacation` actions to plan |
| Weekly schedule | Calendar to see it, `set_schedule` action to change it |
| Home, away and vacation temperatures, limits, frost protection | Numbers |
| Heat control, display rotation, orientation | Selects |
| Child lock, adaptive learning, automatic summer time | Switches |
| Battery, valve and clock problems, mounted, calibrated | Sensors |
| Name on the thermostat | Text |
| Clock | Set automatically, also after changing batteries |

Not available over Bluetooth, so not shown: whether the valve is open or heating, open window
detection and pause. Changing the PIN and updating the firmware are left to the Danfoss app.
Some rarely needed entities are disabled by default.

## Install

1. Copy `custom_components/danfoss_eco` into your `custom_components` folder and restart Home Assistant.
2. Close the Danfoss app. The thermostat accepts one connection at a time.
3. Thermostats in range show up under **Settings → Devices & services**. Choose **Add**, then pair with the
   button, or enter a secret key you already have.

## Good to know

- **It is slow to answer, by design.** The thermostat sleeps and can go more than a minute between
  Bluetooth announcements. Changes show in Home Assistant at once and usually reach the thermostat within a minute.
- **It is read every 2 hours.** You can change this in the options. Danfoss advises about 10 connections a
  day, more shortens battery life. Use the `homeassistant.update_entity` action to read it now.
- **A red light that stays on** means the thermostat is stuck in a Bluetooth connection. Resetting the
  Bluetooth adapter frees it.

## Credits

Built on Danfoss' [Bluetooth API specification](https://assets.danfoss.com/documents/530431/AM537459627139en-000101.pdf),
with earlier knowledge from [libetrv](https://github.com/AdamStrojek/libetrv),
[etrv2mqtt](https://github.com/keton/etrv2mqtt),
[esphome-danfoss-eco](https://github.com/dmitry-cherkas/esphome-danfoss-eco) and Eco2. The clock and
characteristic cache behaviour was worked out by [danfoss-eco-ha](https://github.com/deltasystems-pl/danfoss-eco-ha)
and its forks.
