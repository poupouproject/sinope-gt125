"""The options of a gateway: outdoor temperature, schedules, Neviweb account."""

from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntryState,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_TYPE, UnitOfTemperature
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import selector
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import CONF_NEVIWEB_ID, CONF_OUTDOOR_ENTITY, DOMAIN, TYPE_THERMOSTAT
from .neviweb import DAYS
from .neviweb_coordinator import normal_time
from .neviweb_flow import ACCOUNT_KEYS

CONF_COPY_TO = "copy_to"
CONF_DAY = "day"
CONF_THERMOSTAT = "thermostat"
MAX_PERIODS = 6


class SinopeOptionsFlow(OptionsFlow):
    """Change the options. The menu appears once connected to Neviweb."""

    def __init__(self) -> None:
        """Start with no schedule."""
        self._neviweb_id = ""
        self._name = ""
        self._day = ""
        self._periods: list[dict[str, Any]] = []
        self._not_copied: list[str] = []

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Go to the only option, or offer a menu."""
        if CONF_PASSWORD not in self.config_entry.data:
            return await self.async_step_outdoor()
        return self.async_show_menu(
            step_id="init", menu_options=["schedule", "outdoor", "disconnect"]
        )

    async def async_step_outdoor(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the source of the outdoor temperature, or none."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="outdoor",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Optional(CONF_OUTDOOR_ENTITY): selector.EntitySelector(
                            selector.EntitySelectorConfig(
                                filter=[
                                    {"domain": "weather"},
                                    {
                                        "domain": "sensor",
                                        "device_class": "temperature",
                                    },
                                ]
                            )
                        )
                    }
                ),
                self.config_entry.options,
            ),
        )

    async def async_step_disconnect(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Forget the Neviweb account."""
        if user_input is None:
            return self.async_show_form(step_id="disconnect")
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            data={
                key: value
                for key, value in self.config_entry.data.items()
                if key not in ACCOUNT_KEYS
            },
        )
        return self.async_create_entry(data=dict(self.config_entry.options))

    async def async_step_schedule(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose a thermostat and a day."""
        if (
            self.config_entry.state is not ConfigEntryState.LOADED
            or (neviweb := self.config_entry.runtime_data.neviweb) is None
        ):
            return self.async_abort(reason="entry_not_loaded")
        thermostats = {
            subentry.data[CONF_NEVIWEB_ID]: subentry.title
            for subentry in neviweb.devices()
            if subentry.data[CONF_TYPE] == TYPE_THERMOSTAT
        }
        if not thermostats:
            return self.async_abort(reason="no_thermostat")
        errors: dict[str, str] = {}
        error = ""
        if user_input is not None:
            self._neviweb_id = user_input[CONF_THERMOSTAT]
            self._name = thermostats[self._neviweb_id]
            self._day = user_input[CONF_DAY]
            try:
                await self._async_load()
            except HomeAssistantError as err:
                errors["base"] = "neviweb_failed"
                error = str(err)
            else:
                return await self.async_step_periods()
        return self.async_show_form(
            step_id="schedule",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(
                    {
                        vol.Required(CONF_THERMOSTAT): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=[
                                    selector.SelectOptionDict(value=key, label=name)
                                    for key, name in thermostats.items()
                                ]
                            )
                        ),
                        vol.Required(CONF_DAY): _days(list(DAYS)),
                    }
                ),
                user_input,
            ),
            errors=errors,
            description_placeholders={"error": error},
        )

    async def _async_load(self) -> None:
        periods = await self.config_entry.runtime_data.neviweb.async_schedule(
            self._neviweb_id, self._day
        )
        self._periods = sorted(
            (item for item in periods if item.get("type") == "hour"),
            key=lambda item: normal_time(item["time"]),
        )[:MAX_PERIODS]

    async def async_step_periods(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the periods of the day, add one, copy the day."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return self.async_abort(reason="entry_not_loaded")
        errors: dict[str, str] = {}
        error = ""
        if user_input is not None:
            if problem := self._problem(user_input):
                errors["base"] = problem
            else:
                try:
                    await self._async_save(user_input)
                except HomeAssistantError as err:
                    errors["base"] = "neviweb_failed"
                    error = str(err)
                else:
                    if not self._not_copied:
                        return self.async_create_entry(
                            data=dict(self.config_entry.options)
                        )
                    errors["base"] = "not_copied"
                # Start again from what is saved: a period must not be added twice.
                try:
                    await self._async_load()
                except HomeAssistantError:
                    return self.async_abort(reason="neviweb_failed")
                user_input = None
        fields: dict[Any, Any] = {}
        suggested: dict[str, Any] = {}
        # One empty line to add a period.
        for number in range(1, min(len(self._periods) + 1, MAX_PERIODS) + 1):
            kind = vol.Required if number <= len(self._periods) else vol.Optional
            fields[kind(f"time_{number}")] = selector.TimeSelector()
            fields[kind(f"temperature_{number}")] = self._temperature_selector()
        for number, item in enumerate(self._periods, 1):
            suggested[f"time_{number}"] = f"{normal_time(item['time'])}:00"
            suggested[f"temperature_{number}"] = self._to_user(float(item["value"]))
        fields[vol.Optional(CONF_COPY_TO)] = _days(
            [day for day in DAYS if day != self._day], multiple=True
        )
        return self.async_show_form(
            step_id="periods",
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(fields), user_input or suggested
            ),
            errors=errors,
            description_placeholders={
                "name": self._name,
                "day": await self._async_day_names([self._day]),
                "error": error,
                "not_copied": await self._async_day_names(self._not_copied),
            },
        )

    def _problem(self, user_input: dict[str, Any]) -> str | None:
        """Return what is wrong with the form."""
        times = []
        for number in range(1, MAX_PERIODS + 1):
            time = user_input.get(f"time_{number}")
            if (time is None) != (user_input.get(f"temperature_{number}") is None):
                return "incomplete_period"
            if time is not None:
                times.append(normal_time(time))
        return "same_time" if len(times) != len(set(times)) else None

    async def _async_save(self, user_input: dict[str, Any]) -> None:
        """Send only what has changed."""
        neviweb = self.config_entry.runtime_data.neviweb
        self._not_copied = []
        for number in range(1, MAX_PERIODS + 1):
            if (time := user_input.get(f"time_{number}")) is None:
                continue
            time = normal_time(time)
            shown = user_input[f"temperature_{number}"]
            value = self._from_user(shown)
            known = self._periods[number - 1] if number <= len(self._periods) else None
            if known is None:
                await neviweb.async_set_period(
                    self._neviweb_id, self._day, None, time, value
                )
            elif (
                normal_time(known["time"]) != time
                or self._to_user(float(known["value"])) != shown
            ):
                await neviweb.async_set_period(
                    self._neviweb_id, self._day, known["period"], time, value
                )
        if copy_to := user_input.get(CONF_COPY_TO):
            self._not_copied = await neviweb.async_copy_day(
                self._neviweb_id, self._day, copy_to
            )

    def _temperature_selector(self) -> selector.NumberSelector:
        fahrenheit = self._unit == UnitOfTemperature.FAHRENHEIT
        return selector.NumberSelector(
            selector.NumberSelectorConfig(
                min=self._to_user(5),
                max=self._to_user(36),
                step=1 if fahrenheit else 0.5,
                unit_of_measurement=self._unit,
                mode=selector.NumberSelectorMode.BOX,
            )
        )

    @property
    def _unit(self) -> str:
        return self.hass.config.units.temperature_unit

    def _to_user(self, celsius: float) -> float:
        if self._unit == UnitOfTemperature.CELSIUS:
            return celsius
        return round(
            TemperatureConverter.convert(celsius, UnitOfTemperature.CELSIUS, self._unit)
        )

    def _from_user(self, value: float) -> float:
        if self._unit == UnitOfTemperature.CELSIUS:
            return value
        celsius = TemperatureConverter.convert(
            value, self._unit, UnitOfTemperature.CELSIUS
        )
        return round(celsius, 2)

    async def _async_day_names(self, days: list[str]) -> str:
        """Return the names of the days in the language of the interface."""
        names = await async_get_translations(
            self.hass, self.hass.config.language, "selector", {DOMAIN}
        )
        return ", ".join(
            names.get(f"component.{DOMAIN}.selector.day.options.{day}", day)
            for day in days
        )


def _days(days: list[str], *, multiple: bool = False) -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=days,
            multiple=multiple,
            mode=selector.SelectSelectorMode.DROPDOWN,
            translation_key="day",
        )
    )
