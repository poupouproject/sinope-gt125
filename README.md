# Sinopé GT125 for Home Assistant

Local control of first-generation (Mi-Wi) Sinopé devices through a GT125
gateway: no cloud, no script, no YAML. [Version française](doc/readme_fr.md)

**Version 2 is a beta rewrite.** It was tested against a simulated gateway, not
yet against a real one. The original project is
[claudegel/sinope-gt125](https://github.com/claudegel/sinope-gt125).

## Requirements

- Home Assistant 2026.10 or later
- A GT125 on the same network as Home Assistant

## Installation

1. In HACS, add `https://github.com/poupouproject/sinope-gt125` as a custom
   repository of type *Integration*, then download it.
2. Restart Home Assistant.
3. Go to *Settings > Devices & services > Add integration* and choose
   *Sinopé GT125*. The address is filled in if the gateway is found.
4. Enter the ID written on the back of the GT125, submit, then push its WEB button.
5. On the integration page, choose *Add device*, push both buttons of the
   thermostat and name it. Repeat for each device.

## Devices

Thermostats, light switches, dimmers and load controllers.

## Coming from version 1

The `sinope:` block of `configuration.yaml` is no longer used: remove it and add
the devices again. These version 1 features are not back yet: keypad lock,
backlight, second display, outdoor temperature, LED color, timers, setpoint
limits and power measurement.

## Sharing a problem

Use *Download diagnostics* on the integration page. The file leaves out the API
key, the gateway ID and the address.
