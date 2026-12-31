# Sinopé GT125 for Home Assistant

Local control of first-generation (Mi-Wi) Sinopé devices through a GT125
gateway: no cloud, no script, no YAML. [Version française](doc/readme_fr.md)

**Version 2 is a beta rewrite.** It was tested with a real GT125 and Ouellet
OTH3600-GA-GT thermostats. The other devices, and the import from Neviweb, were only
tested against simulated ones. The original project is
[claudegel/sinope-gt125](https://github.com/claudegel/sinope-gt125).

## Requirements

- Home Assistant 2026.11 or later
- A GT125 on the same network as Home Assistant

## Installation

1. In HACS, add `https://github.com/poupouproject/sinope-gt125` as a custom
   repository of type *Integration*, then download it.
2. Restart Home Assistant.
3. Go to *Settings > Devices & services > Add integration* and choose
   *Sinopé GT125*. The address is filled in if the gateway is found.
4. Enter the ID written on the back of the GT125, submit, then push its WEB button.
5. On the integration page, choose *Add device*, push both buttons of the
   thermostat and name it. Repeat for each device. A thermostat is recognized, and
   its temperature helps to tell which one it is.

## On the page of each device

A setting appears once the device has answered for it, usually within a few minutes.

- **Thermostat:** setpoint, mode, away, minimum, maximum and away setpoints, early
  start, keypad lock, backlight, second display, unit, time format, heating level
  and connected load.
  Some, such as the Ouellet OTH3600-GA-GT, do not know their load: enter it in
  *Connected load to use* to get the *Estimated power*. For the energy in kWh, add
  the *Integral* helper of Home Assistant on that sensor.
- **Light switch, dimmer:** on/off, brightness, keypad lock, timer.
- **Load controller:** on/off, power, connected load, keypad lock, timer.

To show the outdoor temperature on the thermostats, choose its source with
*Configure* on the integration page, then set the second display.

## Replacing a broken device

The settings are saved as they are read. In the menu of the device, choose *Replace
device*: the new device gets the saved settings and keeps the same entities. The
schedule of a thermostat is not included.

## Coming from version 1

1. Make a full backup of Home Assistant: going back to version 1 requires it.
2. Keep the `sinope:` block of `configuration.yaml`, install version 2 and restart.
   The gateways and the devices are imported from it and from the
   `.storage/sinope_devices.json` files. No button to push.
3. Check your devices, then remove the `sinope:` block, as the repair notice says.

**What stays the same:** entity IDs, and so the history, automations and dashboards;
the names you gave in Home Assistant; the `sinope.*` actions; the `temporary` preset;
the attributes such as `heat_level`, `wattage` and `brightness_pct`.

**What changes:**

- The default names lose their prefix: "sinope Office" becomes "Office".
- These attributes are gone: `alarm`, `rssi`, `server`, `backlight state`,
  `operation_mode`, `led_on` and `led_off`.
- `scan_interval`, `my_city` and `time_zone` are ignored. Devices are read every
  minute, and the location and time zone are those of Home Assistant.
- The time is sent to the devices automatically. An automation that does it is no
  longer needed, but does no harm.

Schedules and floor temperatures are not available: their registers are unknown.

## Coming from the Neviweb integration

For those who use [claudegel/sinope-1](https://github.com/claudegel/sinope-1)
(`neviweb:` in `configuration.yaml`) with a GT125. The GT130 is not supported.

1. Make a full backup of Home Assistant: the last step can't be undone.
2. Install this integration next to the other one and pair the GT125, as above. The
   Neviweb app and website keep working.
3. On the integration page, choose *Import from Neviweb*. Every device of this GT125 is
   added with its name and its load, without pushing any button. The account is used
   only for the import: it is not saved.
4. Compare both for a while if you want, then remove the `neviweb:` block and restart.
5. In *Settings > Repairs*, accept to take over the entities. They keep their ID, and so
   their history. Ignore the notice to keep the new entities instead.

**What is not available here:** the `neviweb.*` actions, the `eco` preset, the schedule,
the floor temperature and limits, and the hourly and daily energy. If you need them, keep
both integrations. Automations and templates that use them have to be changed.

## Updates

Home Assistant shows the notes of each version, taken from [CHANGELOG.md](CHANGELOG.md).
To be offered the betas, turn on the *Pre-release* switch of this repository in HACS.

## Sharing a problem

Use *Download diagnostics* on the integration page. The file leaves out the API
key, the gateway ID and the address.
