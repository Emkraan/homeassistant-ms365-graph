"""Tests for the organizer description helper (loaded by path: the package needs Home Assistant)."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "organizer", Path(__file__).parents[1] / "custom_components/ms365_graph/organizer.py"
)
o = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(o)

TAYLEN = {"emailAddress": {"name": "Taylen Smith", "address": "taylen@x.com"}}


def test_other_organizer_prefixes_body():
    raw = {"isOrganizer": False, "organizer": TAYLEN, "bodyPreview": "Teams call"}
    assert o.build_description(raw) == "Organizer: Taylen Smith <taylen@x.com>\nTeams call"


def test_other_organizer_without_body():
    raw = {"isOrganizer": False, "organizer": TAYLEN, "bodyPreview": ""}
    assert o.build_description(raw) == "Organizer: Taylen Smith <taylen@x.com>"


def test_owner_organized_unchanged():
    raw = {"isOrganizer": True, "organizer": TAYLEN, "bodyPreview": "mine"}
    assert o.build_description(raw) == "mine"
    assert o.build_description({"isOrganizer": True, "organizer": TAYLEN}) is None


def test_missing_organizer():
    assert o.build_description({"bodyPreview": "x"}) == "x"
    assert o.organizer_line({"organizer": {"emailAddress": {}}}) is None


def test_name_or_address_only():
    assert (
        o.organizer_line({"organizer": {"emailAddress": {"address": "a@x.com"}}})
        == "Organizer: a@x.com"
    )
    assert o.organizer_line({"organizer": {"emailAddress": {"name": "A"}}}) == "Organizer: A"
