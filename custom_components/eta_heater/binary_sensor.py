"""Binary sensors for on/off values of the ETA heater."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import CONF_CONNECTION, CONNECTION_PTVO_MQTT
from .coordinator import EtaConfigEntry, EtaCoordinator
from .entity import EtaValueEntity, device_info, entries_for_platform
from .naming import EntityName
from .protocol import MonitorEntry

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EtaConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensors from the monitor list."""
    coordinator = entry.runtime_data
    async_add_entities(
        EtaBinarySensor(coordinator, monitor_entry, name)
        for monitor_entry, name in entries_for_platform(
            coordinator, Platform.BINARY_SENSOR
        )
    )
    if entry.data[CONF_CONNECTION] == CONNECTION_PTVO_MQTT:
        async_add_entities([EtaConnectionSensor(coordinator)])


class EtaBinarySensor(EtaValueEntity, BinarySensorEntity):
    """An on/off value of the heater."""

    def __init__(
        self, coordinator: EtaCoordinator, entry: MonitorEntry, name: EntityName
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, entry, name)
        self._attr_device_class = self.value_type.device_class  # type: ignore[assignment]

    @property
    def is_on(self) -> bool:
        """Return True if the value is not zero."""
        return self.raw_value != 0


class EtaConnectionSensor(CoordinatorEntity[EtaCoordinator], BinarySensorEntity):
    """Whether zigbee2mqtt reaches the heater's PTVO device.

    Unknown unless availability is enabled in zigbee2mqtt.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "heater_connection"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY

    def __init__(self, coordinator: EtaCoordinator) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.config_entry.entry_id}_connection"
        self._attr_device_info = device_info(coordinator.config_entry)

    @property
    def available(self) -> bool:
        """Return True; the state comes from zigbee2mqtt, not from reads."""
        return True

    @property
    def is_on(self) -> bool | None:
        """Return True while zigbee2mqtt reports the heater online."""
        return self.coordinator.client.transport.available
