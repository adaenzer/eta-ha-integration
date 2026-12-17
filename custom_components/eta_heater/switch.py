"""Switch to pause reading values from the ETA heater."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .coordinator import EtaConfigEntry, EtaCoordinator
from .entity import device_info

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EtaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switch."""
    async_add_entities([EtaReadValuesSwitch(entry.runtime_data)])


class EtaReadValuesSwitch(CoordinatorEntity[EtaCoordinator], SwitchEntity):
    """Read values regularly; off sends nothing to the heater.

    Useful while the heater is switched off or worked on. The last values
    are shown until they are too old.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "read_values"
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator: EtaCoordinator) -> None:
        """Initialize the switch."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_read_values"
        self._attr_device_info = device_info(coordinator.config_entry)

    @property
    def available(self) -> bool:
        """Return True; the switch also works while reading fails."""
        return True

    @property
    def is_on(self) -> bool:
        """Return True if values are read."""
        return self.coordinator.read_values

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Resume reading values."""
        await self.coordinator.async_set_read_values(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Stop reading values."""
        await self.coordinator.async_set_read_values(False)
