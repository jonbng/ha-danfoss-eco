<p align="center">
  <img src="custom_components/danfoss_eco/brand/icon@2x.png" width="112" alt="">
</p>

<h1 align="center">Danfoss Eco for Home Assistant</h1>

<p align="center">
  Control Danfoss Eco™ radiator thermostats over Bluetooth.<br>
  No add-on, no MQTT, no cloud.
</p>

<p align="center">
  <a href="https://github.com/jonbng/ha-danfoss-eco/actions/workflows/validate.yml"><img src="https://github.com/jonbng/ha-danfoss-eco/actions/workflows/validate.yml/badge.svg" alt="Validate"></a>
  <img src="https://img.shields.io/badge/Home%20Assistant-2026.12%2B-18bcf2" alt="Home Assistant 2026.12 or newer">
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/dashboard-dark.png">
  <img src="docs/images/dashboard.png" alt="A thermostat card with mode and vacation buttons, next to a calendar with the weekly schedule">
</picture>

## Install

[![Open this repository in the Home Assistant Marketplace](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=jonbng&repository=ha-danfoss-eco&category=integration)

1. Use the button above to add this repository to the Marketplace, and install **Danfoss Eco**.
2. Restart Home Assistant.

Or copy `custom_components/danfoss_eco` into your own `custom_components` folder and restart.

> [!NOTE]
> [Clap404/ha-danfoss-eco](https://github.com/Clap404/ha-danfoss-eco) is another integration for the same thermostats,
> and the one listed in HACS. Both use the name `danfoss_eco`, so you can only install one of them.

**You need** Home Assistant 2026.12 or newer, and a Bluetooth adapter within a few meters of the thermostat.

## Set up

1. Close the Danfoss app. The thermostat accepts one connection at a time.
2. Open **Settings → Devices & services**. Thermostats in range show up by themselves. If yours does not,
   choose **Add integration → Danfoss Eco** and press the button on the thermostat.
3. Choose **Pair with the button on the thermostat** and short-press the button once.

<img src="docs/images/pairing.png" width="480" alt="Setup asking to press the button on the thermostat">

You can keep using the Danfoss app. Moving from etrv2mqtt, libetrv or ESPHome? Enter the secret key you already have
instead of pairing.

## What you can do

| On the thermostat | In Home Assistant |
|---|---|
| Temperature, manual and schedule mode | Climate entity: **heat** and **auto** |
| Vacation | **Vacation** preset to start now, actions to plan or cancel |
| Pause | **Pause** preset, holds the lowest temperature until you end it |
| Weekly schedule | Calendar to see it, action to change it |
| Home, away and vacation temperature | Numbers |
| Lowest, highest and frost protection temperature | Numbers |
| Heat control: quick or moderate | Select |
| Display rotation, orientation | Selects |
| Child lock, adaptive learning, automatic summer time | Switches |
| Battery, valve and clock problems, mounted, calibrated | Sensors |
| Name | Text |
| Clock | Set automatically, also after changing batteries |

Rarely needed entities are disabled at first. You can enable them on the device page.

The thermostat does not share whether it is heating or whether it detected an open window, so you will not find
those. Changing the PIN and updating the firmware are left to the Danfoss app.

### Actions

Change the schedule for one or more days. The away temperature applies outside the home periods.

```yaml
action: danfoss_eco.set_schedule
target:
  entity_id: climate.living_room
data:
  days: [mon, tue, wed, thu, fri]
  periods: # up to 3, on the hour or half hour
    - start: "06:00"
      end: "08:00"
    - start: "16:00"
      end: "22:30"
```

Plan a vacation, or end it early with `danfoss_eco.cancel_vacation`.

```yaml
action: danfoss_eco.set_vacation
target:
  entity_id: climate.living_room
data:
  start: "2026-12-24 10:00:00"
  end: "2027-01-02 12:00:00"
  temperature: 15 # optional
```

## Good to know

- **Changes take a moment to arrive.** The thermostat sleeps most of the time. Home Assistant shows your change
  at once, and it usually reaches the thermostat within a minute. More changes right after go through in seconds.
- **The target temperature follows the schedule.** It changes in Home Assistant when a period starts or ends,
  without connecting to the thermostat.
- **Values are read every 2 hours.** Danfoss advises about 10 connections a day, as more shortens the battery
  life. You can change this in the options, or read now with the `homeassistant.update_entity` action.

## Troubleshooting

<details>
<summary><b>The thermostat is not found, or often unavailable</b></summary>

Bluetooth reaches a few meters, less through walls. Move the adapter closer, use a USB extension cable, or check the
batteries. An [ESPHome Bluetooth proxy](https://esphome.io/components/bluetooth_proxy.html) near the thermostat
should work too, but has not been tested with this integration yet.
</details>

<details>
<summary><b>The red light stays on</b></summary>

A short red light means something is connected. If it stays on for minutes, the thermostat is stuck in a connection
and cannot be reached. Turn your Bluetooth adapter off and on, or restart the machine it is in.
</details>

<details>
<summary><b>The temperature changed after a vacation</b></summary>

In manual mode, the thermostat can return to the schedule's home temperature instead of the one you had before.
</details>

<details>
<summary><b>Reporting a problem</b></summary>

Download the diagnostics from the menu of the thermostat on the integration's page and attach them to an
[issue](https://github.com/jonbng/ha-danfoss-eco/issues). The secret key, PIN and address are left out.
</details>

<!-- ha-marketplace:exclude-start -->
## Contributing

[How it works](docs/architecture.md) explains the Bluetooth side and why the connection code looks the way it does.

```bash
uv venv --python 3.14 && uv pip install -r requirements-dev.txt
uv run --no-project pytest
uv run --no-project ruff check
```
<!-- ha-marketplace:exclude-end -->

## Credits

Built on Danfoss' [Bluetooth API specification](https://assets.danfoss.com/documents/530431/AM537459627139en-000101.pdf)
and what these projects found out before:
[libetrv](https://github.com/AdamStrojek/libetrv),
[etrv2mqtt](https://github.com/keton/etrv2mqtt),
[esphome-danfoss-eco](https://github.com/dmitry-cherkas/esphome-danfoss-eco),
[Eco2](https://github.com/olefriis/Eco2) and
[danfoss-eco-ha](https://github.com/deltasystems-pl/danfoss-eco-ha) with its forks, and
[ha-danfoss-eco](https://github.com/Clap404/ha-danfoss-eco) by Clap404 for pause mode and the clock error.

This project is not affiliated with Danfoss. Danfoss and Danfoss Eco are trademarks of Danfoss A/S.
