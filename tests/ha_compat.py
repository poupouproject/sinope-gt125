"""Prepare the environment before the test plugin starts. Loaded by pytest.ini."""

from homeassistant.components import logger
from homeassistant.components.logger import helpers

# Home Assistant loads custom_components from its test folder otherwise, and the
# tests that patch this integration do not find it.
import custom_components.sinope  # noqa: F401

# The plugin looks for this function where it was in Home Assistant 2026.10. Remove
# this once it follows.
if not hasattr(logger, "_clear_logger_overwrites"):
    logger._clear_logger_overwrites = helpers._clear_logger_overwrites
