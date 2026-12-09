"""Problems shown in Settings > System > Repairs.

Each problem is raised while it lasts and cleared as soon as it is gone, so
the Repairs list always reflects the camera's current state.
"""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import issue_registry as ir

from .const import DOMAIN

DOCS = "https://github.com/TeebooTed/ha-kasa-ec70#things-to-know"

ISSUE_FOLDER = "folder_not_writable"
ISSUE_STREAM_DOWN = "stream_down"

_SEVERITY = {
    ISSUE_FOLDER: ir.IssueSeverity.ERROR,
    ISSUE_STREAM_DOWN: ir.IssueSeverity.WARNING,
}


def issue_id(entry: ConfigEntry, key: str) -> str:
    return f"{key}_{entry.entry_id}"


@callback
def set_issue(hass: HomeAssistant, entry: ConfigEntry, key: str, active: bool,
              placeholders: dict[str, str] | None = None) -> None:
    """Raise or clear one problem for this camera."""
    if active:
        ir.async_create_issue(
            hass, DOMAIN, issue_id(entry, key),
            is_fixable=False,
            is_persistent=False,
            severity=_SEVERITY[key],
            translation_key=key,
            translation_placeholders={"name": entry.title, **(placeholders or {})},
            learn_more_url=DOCS,
        )
    else:
        ir.async_delete_issue(hass, DOMAIN, issue_id(entry, key))


@callback
def clear_all(hass: HomeAssistant, entry: ConfigEntry) -> None:
    for key in _SEVERITY:
        ir.async_delete_issue(hass, DOMAIN, issue_id(entry, key))
