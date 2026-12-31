"""Constants for the Sinopé GT125 integration."""

from datetime import timedelta

DOMAIN = "sinope"

CONF_GATEWAY_ID = "gateway_id"
CONF_DEVICE_ID = "device_id"
CONF_DEVICES = "devices"
CONF_NEVIWEB_ID = "neviweb_id"
CONF_NEVIWEB_TYPE = "neviweb_type"
CONF_NEVIWEB_LOCATION = "neviweb_location"
CONF_STAY_CONNECTED = "stay_connected"
CONF_OUTDOOR_ENTITY = "outdoor_entity"
CONF_RESTORE = "restore"
CONF_SUBENTRIES = "subentries"
# Load entered by the user, in watts: lights and some thermostats don't know it.
CONF_WATTAGE = "wattage"

SUBENTRY_DEVICE = "device"
# Never stored: it only offers another way to add devices.
SUBENTRY_NEVIWEB = "neviweb"

# The integration claudegel/sinope-1, whose entities can be taken over.
NEVIWEB_DOMAIN = "neviweb"

TYPE_THERMOSTAT = "thermostat"
TYPE_LIGHT = "light"
TYPE_DIMMER = "dimmer"
TYPE_LOAD_CONTROLLER = "load_controller"
DEVICE_TYPES = [TYPE_THERMOSTAT, TYPE_LIGHT, TYPE_DIMMER, TYPE_LOAD_CONTROLLER]

SCAN_INTERVAL = timedelta(seconds=60)
# Each unanswered read blocks the gateway for about 11 s.
SILENT_DEVICE_RETRY = timedelta(minutes=5)
# Settings are read again this often, a few at each poll.
SETTINGS_INTERVAL = timedelta(hours=1)
SETTINGS_PER_POLL = 4
# A setting that a device never answers is tried again this often.
MISSING_SETTING_RETRY = timedelta(days=1)
# The thermostats stop showing it when it is over an hour old.
OUTDOOR_INTERVAL = timedelta(minutes=30)
# Thermostats run their own schedule and need the time to do it.
CLOCK_INTERVAL = timedelta(hours=12)
