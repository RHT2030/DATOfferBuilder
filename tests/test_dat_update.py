"""OCR directionals, schedules and state abbreviations."""
import datetime
import pytest
from load_parser import parse_dat_text
TODAY = datetime.date(2026, 11, 20)


@pytest.mark.parametrize("direction", ["N", "S", "E", "W"])
@pytest.mark.parametrize("pin", ["", "Ä ", "O "])
def test_pin_cleanup_preserves_single_letter_city_directionals(direction, pin):
    fields = parse_dat_text(f"{pin}{direction} Las Vegas, NV\nTulsa, 0K", today=TODAY)
    assert (fields["pu_location"], fields["del_location"]) == (f"{direction} Las Vegas, NV", "Tulsa, OK")


@pytest.mark.parametrize("raw,expected", [
    ("08-1400", "8AM to 2PM"),
    ("08-1430", "8AM to 2:30PM"),
    ("00-0800", "12AM to 8AM"),
    ("By 08-1400", "By 8AM to 2PM"),
])
def test_abbreviated_military_range_keeps_both_endpoints(raw, expected):
    fields = parse_dat_text(f"Pickup Alamo, NV\nNov 23 {raw}\nDelivery Tulsa, OK", today=TODAY)
    assert fields["pu_time"] == expected
    assert fields["del_time"] == ""


@pytest.mark.parametrize("state", ["N0", "0X", "00"])
def test_state_ocr_correction_requires_a_valid_state(state):
    fields = parse_dat_text(f"Pickup Alamo, {state}\nDelivery Tulsa, OK", today=TODAY)
    assert fields["pu_location"] == ""
    assert fields["del_location"] == "Tulsa, OK"


def test_abbreviated_time_range_is_not_taken_from_reference_or_price():
    fields = parse_dat_text("Pickup Alamo, NV\nNov 23\nReference ID 08-1400\nDelivery Tulsa, OK\n$1400", today=TODAY)
    assert (fields["pu_time"], fields["del_time"], fields["reference_id"]) == ("", "", "08-1400")
