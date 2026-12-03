"""Pure funnel rules: schedule parsing and store hours."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.agent.visit_funnel import StoreHours, parse_schedule, validate_slot

TZ = ZoneInfo("America/Porto_Velho")
THURSDAY = datetime(2026, 12, 3, 15, 0, tzinfo=TZ)
HOURS = StoreHours.parse("seg-sab 10:00-22:00; dom 14:00-22:00")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Sábado de manhã", (date(2026, 12, 5), "manhã", None)),
        ("amanhã à tarde", (date(2026, 12, 4), "tarde", None)),
        ("Sexta 18h", (date(2026, 12, 4), "noite", "18h")),
        ("hoje às 16:30", (date(2026, 12, 3), "tarde", "16h30")),
        ("depois de amanhã de manhã", (date(2026, 12, 5), "manhã", None)),
        ("dia 10 à noite", (date(2026, 12, 10), "noite", None)),
        ("quinta que vem", (date(2026, 12, 10), None, None)),
        ("sábado", (date(2026, 12, 5), None, None)),
        ("de tarde", (None, "tarde", None)),
    ],
)
def test_relative_schedule_is_resolved_from_the_store_clock(text, expected):
    slot = parse_schedule(text, THURSDAY)
    assert (slot.day, slot.period, slot.time) == expected


@pytest.mark.parametrize(
    "text", ["Quero conhecer o B10", "autonomia de 400 km", "tenho 2 filhos", "Vou pensar"]
)
def test_text_without_schedule_is_ignored(text):
    slot = parse_schedule(text, THURSDAY)
    assert (slot.day, slot.period, slot.time) == (None, None, None)


def test_store_hours_describe_and_reject_closed_windows():
    assert HOURS.describe() == "de segunda a sábado, das 10h às 22h, e domingo, das 14h às 22h"
    sunday = parse_schedule("domingo de manhã", THURSDAY)
    issue = validate_slot(sunday, HOURS, THURSDAY)
    assert issue and "14h" in issue.text and issue.suggested_period == "tarde"
    late = parse_schedule("sexta 23h", THURSDAY)
    assert "22h" in validate_slot(late, HOURS, THURSDAY).text
    past = parse_schedule("hoje de manhã", THURSDAY)
    assert validate_slot(past, HOURS, THURSDAY) is not None
    assert validate_slot(parse_schedule("sábado à tarde", THURSDAY), HOURS, THURSDAY) is None


def test_invalid_hours_configuration_fails_fast():
    with pytest.raises(ValueError):
        StoreHours.parse("seg-sab 25:00-22:00")
    with pytest.raises(ValueError):
        StoreHours.parse("toda hora")
