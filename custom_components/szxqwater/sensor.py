"""Read-only water service sensors, grouped by linked household."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import EntityCategory, UnitOfVolume
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import WaterConfigEntry, WaterCoordinator

PARALLEL_UPDATES = 0


def _money(key: str) -> SensorEntityDescription:
    return SensorEntityDescription(
        key=key,
        translation_key=key,
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement="CNY",
        suggested_display_precision=2,
    )


def _usage(key: str) -> SensorEntityDescription:
    return SensorEntityDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        icon="mdi:water",
    )


def _price(key: str) -> SensorEntityDescription:
    return SensorEntityDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement="CNY/m³",
        icon="mdi:currency-cny",
    )


SENSORS = (
    _money("arrears"),
    _money("prepaid"),
    _money("net_due"),
    SensorEntityDescription(
        key="bill_period", translation_key="bill_period", icon="mdi:calendar-month"
    ),
    SensorEntityDescription(
        key="bill_date",
        translation_key="bill_date",
        device_class=SensorDeviceClass.DATE,
    ),
    SensorEntityDescription(
        key="payment_status",
        translation_key="payment_status",
        device_class=SensorDeviceClass.ENUM,
        options=["unpaid", "settled"],
        icon="mdi:receipt-text-check",
    ),
    _money("bill_amount"),
    _usage("bill_usage"),
    _price("bill_unit_price"),
    _usage("reading_start"),
    SensorEntityDescription(
        key="reading_end",
        translation_key="reading_end",
        device_class=SensorDeviceClass.WATER,
        native_unit_of_measurement=UnitOfVolume.CUBIC_METERS,
        state_class=SensorStateClass.TOTAL_INCREASING,
    ),
    _money("current_balance"),
    _money("previous_balance"),
    _money("previous_amount"),
    _usage("previous_usage"),
    _money("year_amount"),
    _usage("year_usage"),
    _usage("tier_1_limit"),
    _usage("tier_2_limit"),
    _usage("tier_1_remaining"),
    SensorEntityDescription(
        key="bill_count", translation_key="bill_count", icon="mdi:counter"
    ),
    *(
        SensorEntityDescription(
            key=key,
            translation_key=key,
            device_class=SensorDeviceClass.TIMESTAMP,
            entity_category=EntityCategory.DIAGNOSTIC,
        )
        for key in ("last_update", "session_started")
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: WaterConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Discover households on startup and on subsequent coordinator refreshes."""
    coordinator = entry.runtime_data
    known: set[str] = set()

    @callback
    def discover() -> None:
        if not coordinator.last_update_success:
            return
        new = coordinator.data.keys() - known
        if new:
            known.update(new)
            async_add_entities(
                WaterSensor(coordinator, household, description)
                for household in sorted(new)
                for description in SENSORS
            )

    discover()
    entry.async_on_unload(coordinator.async_add_listener(discover))


class WaterSensor(CoordinatorEntity[WaterCoordinator], SensorEntity):
    """Present one value from a shared, sanitized household snapshot."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: WaterCoordinator,
        household: str,
        description: SensorEntityDescription,
    ) -> None:
        """The household key is an opaque digest scoped to the login."""
        super().__init__(coordinator, context=household)
        self.entity_description = description
        self._household = household
        self._attr_unique_id = f"{household}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, household)},
            entry_type=DeviceEntryType.SERVICE,
            name=coordinator.data[household]["label"],
            manufacturer="苏州高新区自来水有限公司",
            configuration_url="https://www.szxqwater.com/wangting/BillPaymentList",
        )

    @property
    def suggested_object_id(self) -> str:
        """Use a stable metric suffix independently of the selected language."""
        return self.entity_description.key

    @property
    def available(self) -> bool:
        """Handle unlinked households without recreating entities on rebind."""
        return super().available and self._household in self.coordinator.data

    @property
    def native_value(self) -> StateType | date | datetime | Decimal:
        """Missing optional values are unknown, including unreported balances."""
        return self.coordinator.data.get(self._household, {}).get(
            self.entity_description.key
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Expose only curated history and the verified session age."""
        values = self.coordinator.data.get(self._household, {})
        if self.entity_description.key == "bill_period":
            attributes = {"bills": values.get("bills", [])}
            if comparisons := values.get("comparison_bills"):
                attributes["comparison_bills"] = comparisons
            return attributes
        if self.entity_description.key == "session_started":
            return {"session_age_hours": values.get("session_age_hours")}
        return None
