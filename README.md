# Danfoss Eco for Home Assistant

Control Danfoss Eco (eTRV) radiator thermostats over Bluetooth. No add-on, MQTT or cloud.
Needs Home Assistant 2026.12 or newer.

## What you get

- **Climate**: target temperature, room temperature, manual (heat) and schedule (auto), and an away preset for vacation mode
- **Calendar**: the thermostat's weekly home schedule, read-only
- **Settings**: temperature limits, frost protection, vacation temperature, child lock, adaptive learning, display flip
- **Status**: battery, valve and clock problems, last contact

The thermostat does not report whether it is heating, so that is not shown.

## Install

1. Copy `custom_components/danfoss_eco` into your `custom_components` folder and restart Home Assistant.
2. Close the Danfoss app. The thermostat accepts one connection at a time.
3. Thermostats in range show up under **Settings → Devices & services**. Choose **Add**, then pair with the
   button, or enter a secret key you already have.

## Good to know

- **It is slow to answer, by design.** The thermostat sleeps and can go more than a minute between
  Bluetooth announcements. Changes show in Home Assistant at once and usually reach the thermostat within a minute.
- **It is read every 30 minutes.** You can change this in the options. Reading more often uses more battery.
- **A red light that stays on** means the thermostat is stuck in a Bluetooth connection. Resetting the
  Bluetooth adapter frees it.

## Credits

Protocol knowledge from [libetrv](https://github.com/AdamStrojek/libetrv),
[etrv2mqtt](https://github.com/keton/etrv2mqtt),
[esphome-danfoss-eco](https://github.com/dmitry-cherkas/esphome-danfoss-eco) and Eco2.
