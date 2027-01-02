"""Button platform for FusionSolar Plus V3 (next ride of the wallbox)."""

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .charger_entities import async_setup_charger


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the wallbox entities of this platform."""
    async_setup_charger(entry, async_add_entities, "button")
