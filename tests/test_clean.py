"""Phase 1 field parser tests on hand-built values. No network."""

from __future__ import annotations

import math

import pandas as pd

from app.ingestion.clean import (
    parse_cost,
    parse_list_field,
    parse_rating,
    parse_votes,
    parse_yes_no,
    repair_name,
)


def test_rating_normal_and_spaced() -> None:
    assert parse_rating("4.1/5") == 4.1
    assert parse_rating("4.1 / 5") == 4.1


def test_rating_bare_number() -> None:
    assert parse_rating("4") == 4.0


def test_rating_unrated_tokens() -> None:
    for value in ("NEW", "new", "-", "", "nan", "null", "None", None, float("nan")):
        assert parse_rating(value) is None


def test_rating_out_of_range() -> None:
    assert parse_rating("6/5") is None
    assert parse_rating("-1/5") is None


def test_rating_exact_ends() -> None:
    assert parse_rating("0/5") == 0.0
    assert parse_rating("5/5") == 5.0


def test_cost_thousands_and_rupee() -> None:
    assert parse_cost("1,200") == 1200
    assert parse_cost("₹ 800") == 800


def test_cost_zero_and_decimal() -> None:
    assert parse_cost("0") == 0
    assert parse_cost("800.5") == 800


def test_cost_garbage() -> None:
    assert parse_cost("abc") is None
    assert parse_cost("") is None
    assert parse_cost(None) is None


def test_votes_comma_missing_negative() -> None:
    assert parse_votes("2,556") == 2556
    assert parse_votes("") == 0
    assert parse_votes(None) == 0
    assert parse_votes("-3") == 0


def test_list_field_spacing_and_empties() -> None:
    assert parse_list_field(" Italian, Chinese ") == ["Italian", "Chinese"]
    assert parse_list_field("Italian,, Chinese,") == ["Italian", "Chinese"]
    assert parse_list_field(",,,") == []
    assert parse_list_field(None) == []


def test_yes_no_case_and_other_flags() -> None:
    assert parse_yes_no("Yes") is True
    assert parse_yes_no("yes") is True
    assert parse_yes_no("NO") is False
    assert parse_yes_no("Y") is False
    assert parse_yes_no("1") is False
    assert parse_yes_no("true") is False


def test_repair_name_mojibake_and_blank() -> None:
    assert repair_name("CafÃ©") == "Café"
    assert repair_name("   ") == ""
    # Already-valid UTF-8 names stay unchanged.
    assert repair_name("Spice Elephant") == "Spice Elephant"
    assert repair_name("Café") == "Café"


def test_repair_name_undoes_repeated_cafe_encoding() -> None:
    garbled = "Sector 7 Café"
    for _ in range(4):
        garbled = garbled.encode("utf-8").decode("latin-1")
    assert "Café" not in garbled
    assert repair_name(garbled) == "Sector 7 Café"
    assert repair_name("Brother\u0092s Bar") == "Brother’s Bar"


def test_repair_name_failed_round_trip_keeps_original() -> None:
    original = "Good Place \u2603"
    assert repair_name(original) == original


def test_hand_built_table_column_clean() -> None:
    frame = pd.DataFrame(
        {
            "rate": ["4.1/5", "NEW", "3.8 / 5", "6/5"],
            "approx_cost(for two people)": ["1,200", "₹ 800", "abc", "800.5"],
            "votes": ["2,556", "", "-3", "10"],
            "cuisines": [" Italian, Chinese ", "Cafe,, Italian,", ",,,", "Thai"],
            "online_order": ["Yes", "NO", "Y", "yes"],
            "name": ["CafÃ© Down The Alley", "  ", "Spice Elephant", "Jalsa"],
        }
    )

    ratings = [parse_rating(value) for value in frame["rate"]]
    costs = [parse_cost(value) for value in frame["approx_cost(for two people)"]]
    votes = [parse_votes(value) for value in frame["votes"]]
    cuisines = [parse_list_field(value) for value in frame["cuisines"]]
    flags = [parse_yes_no(value) for value in frame["online_order"]]
    names = [repair_name(value) for value in frame["name"]]

    assert ratings == [4.1, None, 3.8, None]
    assert costs == [1200, 800, None, 800]
    assert votes == [2556, 0, 0, 10]
    assert cuisines == [
        ["Italian", "Chinese"],
        ["Cafe", "Italian"],
        [],
        ["Thai"],
    ]
    assert flags == [True, False, False, True]
    assert names[0] == "Café Down The Alley"
    assert names[1] == ""
    assert names[2] == "Spice Elephant"
    assert not any(isinstance(value, float) and math.isnan(value) for value in ratings)
