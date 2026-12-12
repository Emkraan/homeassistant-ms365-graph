"""Pure helpers for the To Do list exclusion option (no Home Assistant imports)."""

from __future__ import annotations


def clean_exclusions(values: list[str] | None) -> list[str]:
    """Normalise entries: trimmed, lower-case, de-duplicated, sorted."""
    return sorted({v.strip().lower() for v in (values or []) if v and v.strip()})


def is_excluded(user: str, list_name: str, exclusions: list[str]) -> bool:
    """True when an entry names this list.

    An entry is either a list name (every user) or ``user|list name`` where ``user`` is the
    full address or its local part. Matching ignores case and surrounding spaces.
    """
    user = user.strip().lower()
    local = user.split("@")[0]
    name = list_name.strip().lower()
    for entry in exclusions:
        entry = entry.strip().lower()
        if "|" in entry:
            who, _, what = entry.partition("|")
            if what.strip() == name and who.strip() in (user, local):
                return True
        elif entry == name:
            return True
    return False
