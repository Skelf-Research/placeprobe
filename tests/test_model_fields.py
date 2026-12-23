"""Imperfect model fields keep useful output without overstating certainty."""

import pytest
from conftest import FakeClient

from placeprobe.analyzer import AnalysisResult, Place, analyze_image


@pytest.mark.parametrize(
    ("payload", "field", "expected"),
    [
        ({"summary": None}, "summary", ""),
        ({"caveats": ["a", "b"]}, "caveats", "a; b"),
        ({"clues": "one clue"}, "clues", ["one clue"]),
        ({"locations": [{"name": 123}]}, "locations", [{"name": "123"}]),
    ],
)
def test_irregular_fields_validate(payload, field, expected, settings):
    result = analyze_image(b"synthetic", settings, client=FakeClient(payload))
    value = getattr(result, field)
    if field == "locations":
        assert value[0].name == expected[0]["name"]
    else:
        assert value == expected


@pytest.mark.parametrize("field", ["name", "reasoning", "country"])
def test_place_text_fields_accept_numbers(field):
    values = {"name": "test", field: 123}
    assert getattr(Place(**values), field) == "123"


def test_optional_text_keeps_null_and_clues_keep_lists():
    result = AnalysisResult.model_validate({"clues": ["a", 2, None]})
    assert result.clues == ["a", "2"]
    assert result.caveats is None
    place = Place(name="test", country=None, reasoning=None)
    assert place.country is None
    assert place.reasoning is None


@pytest.mark.parametrize("value", ["NaN", float("nan"), float("inf"), "Infinity", "-Infinity"])
def test_nonfinite_confidence_means_no_confidence(value):
    assert Place(name="test", confidence=value).confidence == 0.0


@pytest.mark.parametrize(("value", "expected"), [(0, 0), (0.8, 0.8), (80, 0.8), (120, 1), (-1, 0)])
def test_finite_confidence_stays_normalized(value, expected):
    assert Place(name="test", confidence=value).confidence == expected
