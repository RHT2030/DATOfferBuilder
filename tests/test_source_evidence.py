"""Measured source mapping, including transformed schedules and ambiguous pages."""
import datetime
from types import SimpleNamespace

import pytest
from PIL import Image

from ocr_worker import _Word, _source_evidence, _verify_trip_dates
from source_evidence import find_field_evidence


def line(text, x=20, y=20):
    words = []
    for token in text.split():
        width = len(token) * 6
        words.append(SimpleNamespace(text=token, bounding_rect=SimpleNamespace(x=x, y=y, width=width, height=12)))
        x += width + 4
    return SimpleNamespace(text=text, words=words)


def evidence(rows):
    """Rows are (panel name, OCR text, x, y), with None for raw-only words."""
    lines, panels = [], {}
    for panel, text, x, y in rows:
        source = line(text, x, y)
        lines.append(source)
        if panel:
            panels.setdefault(panel, []).append([
                _Word(word.text, word.bounding_rect.x, word.bounding_rect.y,
                      word.bounding_rect.width, word.bounding_rect.height) for word in source.words
            ])
    return _source_evidence(lines, panels, (1600, 1000), (1600, 1000))


def texts_for(rects, source):
    return {word["text"] for words in source["panels"].values() for word in words
            if tuple(word["rect"]) in rects} | {
                word["text"] for word in source["words"] if tuple(word["rect"]) in rects
            }


def test_key_fields_match_only_their_measured_panel_words_and_keep_unicode():
    source = evidence([
        (None, "Montréal, QC", 20, 5),
        (None, "Weight 14,450 lbs", 900, 500),
        ("trip", "Trip", 20, 30),
        ("trip", "Montréal, QC (21)", 20, 60),
        ("trip", "Tomorrow By 1500", 20, 90),
        ("trip", "Trois-Rivières, QC", 20, 120),
        ("trip", "Today 0700-1500", 20, 150),
        ("equipment", "Weight 14,450 lbs", 20, 200),
        ("equipment", "Commodity General Freight", 20, 230),
        ("equipment", "Reference ID 123456", 20, 260),
        ("calculator", "Trip 1088 mi", 600, 60),
        ("calculator", "Deadhead Origin 21 mi", 600, 90),
        ("calculator", "Total Pay $3,073", 600, 120),
    ])
    fields = dict(pu_location="Montréal, QC", del_location="Trois-Rivières, QC",
                  pu_day="Tomorrow", del_day="Today", pu_time="By 3PM", del_time="7AM to 3PM",
                  weight="14,450", commodity="General Freight", reference_id="123456",
                  miles="1088", deadhead="21", rate="3073")
    result = find_field_evidence(fields, source)
    assert set(result) == set(fields)
    assert texts_for(result["pu_time"], source) == {"By", "1500"}
    assert texts_for(result["del_time"], source) == {"0700-1500"}
    assert all(rect[1] == 60 for rect in result["pu_location"])
    assert all(rect[1] == 200 for rect in result["weight"])
    assert "pu_location" not in find_field_evidence({"pu_location": "Montreal, QC"}, source)
    assert find_field_evidence({"pu_time": "By 4PM", "reference_id": "123457"}, source) == {}


def test_ready_now_until_requires_both_trip_and_explicit_comment_components():
    rows = [
        ("trip", "Trip", 20, 10),
        ("trip", "Greensboro, NC", 20, 40),
        ("trip", "Ready now", 20, 70),
        ("trip", "Nashville, TN", 20, 100),
        (None, "COMMENTS", 20, 200),
        (None, "open shipping until 1500, deliver 0700-1500", 20, 230),
        (None, "MARKET RATES", 600, 260),
    ]
    fields = dict(pu_location="Greensboro, NC", del_location="Nashville, TN",
                  pu_time="Ready now until 3PM", del_time="7AM to 3PM")
    source = evidence(rows)
    result = find_field_evidence(fields, source)
    assert texts_for(result["pu_time"], source) == {"Ready", "now", "shipping", "until", "1500,"}
    assert texts_for(result["del_time"], source) == {"0700-1500"}
    assert "pu_time" not in find_field_evidence(fields, evidence(rows[:4]))


@pytest.mark.parametrize("raw,display", [
    ("By 1500", "By 3PM"), ("No earlier than 0700", "No earlier than 7AM"),
    ("7-9am", "7AM to 9AM"), ("08-1400", "8AM to 2PM"), ("By 08-1430", "By 8AM to 2:30PM"),
    ("FCFS", "FCFS"), ("Appointment only", "Appointment only"),
])
def test_complete_qualifier_or_range_is_highlighted(raw, display):
    source = evidence([("trip", "Pickup Montréal, QC", 20, 10), ("trip", raw, 20, 40)])
    result = find_field_evidence({"pu_location": "Montréal, QC", "pu_time": display}, source)
    assert texts_for(result["pu_time"], source) == set(raw.split())


def test_state_ocr_alias_is_only_normalized_for_location_evidence():
    source = evidence([
        ("trip", "Tulsa, 0K", 20, 10),
        ("equipment", "Reference ID 0K-123", 20, 40),
    ])
    result = find_field_evidence(dict(pu_location="Tulsa, OK", reference_id="OK-123"), source)
    assert set(result) == {"pu_location"}
    assert texts_for(result["pu_location"], source) == {"Tulsa,", "0K"}


def test_dates_convert_to_weekdays_at_their_own_stop():
    source = evidence([
        ("trip", "Brunswick, OH", 20, 10),
        ("trip", "2026-11-16 07:00", 20, 40),
        ("trip", "Sulphur Spgs, TX", 20, 70),
        ("trip", "2026-11-18 07:00", 20, 100),
    ])
    result = find_field_evidence(dict(pu_location="Brunswick, OH", del_location="Sulphur Spgs, TX",
                                      pu_day="Monday", del_day="Wednesday"), source,
                                 today=datetime.date(2026, 11, 16))
    assert texts_for(result["del_day"], source) == {"2026-11-18"}
    assert texts_for(result["pu_day"], source) == {"2026-11-16"}


def test_unanchored_repeated_search_results_have_no_invented_match():
    source = evidence([
        (None, "Pickup Brunswick, OH Monday 0700", 20, 10),
        (None, "Pickup Brunswick, OH Monday 0700", 20, 100),
        (None, "Loaded miles 1088", 20, 200),
        (None, "Loaded miles 1088", 20, 300),
    ])
    fields = dict(pu_location="Brunswick, OH", pu_day="Monday", pu_time="7AM", miles="1088")
    assert find_field_evidence(fields, source) == {}


def test_bad_or_missing_geometry_and_calculated_totals_stay_unavailable():
    assert find_field_evidence({"weight": "1000"}, None) == {}
    bad = {"image_size": [100, 100], "words": [{"text": "1000", "rect": [0, 0, float("nan"), 20]}]}
    assert find_field_evidence({"weight": "1000"}, bad) == {}
    source = evidence([("calculator", "Trip 1088 mi", 20, 10), ("calculator", "Deadhead Origin 21 mi", 20, 40)])
    assert find_field_evidence({"total_miles": "1109", "miles": "999"}, source) == {}


@pytest.mark.parametrize("input_size,prepared_size", [((1299, 100), (3000, 230)), ((5001, 3001), (3800, 2280))])
def test_word_bounds_reverse_both_resize_axes_exactly(input_size, prepared_size):
    source = _source_evidence([line("Date", 100, 20)], {}, input_size, prepared_size)
    bounds = source["words"][0]["rect"]
    assert bounds == pytest.approx([100 * input_size[0] / prepared_size[0], 20 * input_size[1] / prepared_size[1],
                                   124 * input_size[0] / prepared_size[0], 32 * input_size[1] / prepared_size[1]])


def test_local_date_correction_retains_actual_local_geometry():
    panels = {"trip": [[_Word("2026-11-16", 100, 100, 80, 12), _Word("0700", 185, 100, 30, 12)]]}
    calls = []
    def recognize(crop):
        calls.append(crop.size)
        return [line("2026-11-18", 12, 12)]
    assert _verify_trip_dates(Image.new("L", (400, 400)), panels, recognize) == []
    assert len(calls) == 2
    corrected = panels["trip"][0][0]
    assert corrected.text == "2026-11-18"
    assert (corrected.x, corrected.y, corrected.width, corrected.height) == pytest.approx((100, 100, 20, 4))
    assert panels["trip"][0][1].text == "0700"


def test_disagreeing_local_dates_clear_only_the_unverified_date():
    panels = {"trip": [[_Word("2026-11-16", 100, 100, 80, 12), _Word("0700", 185, 100, 30, 12)]]}
    responses = iter([[line("2026-11-18")], [line("2026-11-16")]])
    warnings = _verify_trip_dates(Image.new("L", (400, 400)), panels, lambda crop: next(responses))
    assert warnings
    assert [word.text for word in panels["trip"][0]] == ["0700"]
