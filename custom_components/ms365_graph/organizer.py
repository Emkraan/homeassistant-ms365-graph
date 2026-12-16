"""Pure helper that carries a Graph event's organizer inside the description (no Home Assistant imports)."""

from __future__ import annotations

PREFIX = "Organizer: "


def organizer_line(raw: dict) -> str | None:
    """Return ``Organizer: Name <address>`` when someone else organized the event, else None."""
    if raw.get("isOrganizer"):
        return None
    addr = ((raw.get("organizer") or {}).get("emailAddress")) or {}
    name = (addr.get("name") or "").strip()
    mail = (addr.get("address") or "").strip()
    if not name and not mail:
        return None
    if name and mail:
        return f"{PREFIX}{name} <{mail}>"
    return f"{PREFIX}{name or mail}"


def build_description(raw: dict) -> str | None:
    """Body preview, prefixed with the organizer line for events the mailbox owner did not organize."""
    body = raw.get("bodyPreview") or None
    line = organizer_line(raw)
    if not line:
        return body
    return f"{line}\n{body}" if body else line
