"""Tests for the To Do exclusion matcher (loaded by path: the package needs Home Assistant)."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "filters", Path(__file__).parents[1] / "custom_components/ms365_graph/filters.py"
)
f = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(f)


def test_name_applies_to_every_user():
    assert f.is_excluded("a@x.com", "Tasks", ["tasks"])
    assert f.is_excluded("b@x.com", " tasks ", ["tasks"])


def test_user_scoped_entry():
    ex = ["nicole.pierre|shopping list"]
    assert f.is_excluded("Nicole.Pierre@emkraan.com", "Shopping List", ex)
    assert f.is_excluded(
        "nicole.pierre@emkraan.com", "Shopping List", ["nicole.pierre@emkraan.com|shopping list"]
    )
    assert not f.is_excluded("richard.pierre@emkraan.com", "Shopping List", ex)


def test_no_match_and_empty():
    assert not f.is_excluded("a@x.com", "Tasks", [])
    assert not f.is_excluded("a@x.com", "Tasks", ["task"])


def test_clean():
    assert f.clean_exclusions([" Tasks ", "tasks", "", None, "B|C"]) == ["b|c", "tasks"]
