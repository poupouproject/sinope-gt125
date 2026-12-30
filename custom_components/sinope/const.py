"""Constants for the Sinopé GT125 integration."""

from datetime import timedelta

DOMAIN = "sinope"

CONF_GATEWAY_ID = "gateway_id"
CONF_DEVICE_ID = "device_id"

SUBENTRY_DEVICE = "device"

TYPE_THERMOSTAT = "thermostat"
TYPE_LIGHT = "light"
TYPE_DIMMER = "dimmer"
TYPE_LOAD_CONTROLLER = "load_controller"
DEVICE_TYPES = [TYPE_THERMOSTAT, TYPE_LIGHT, TYPE_DIMMER, TYPE_LOAD_CONTROLLER]

SCAN_INTERVAL = timedelta(seconds=60)
# Each unanswered read blocks the gateway for about 11 s.
SILENT_DEVICE_RETRY = timedelta(minutes=5)
LIMITS_INTERVAL = timedelta(hours=1)
# Thermostats run their own schedule and need the time to do it.
CLOCK_INTERVAL = timedelta(hours=12)
