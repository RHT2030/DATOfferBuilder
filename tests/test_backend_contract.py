"""The parser, validation and formatter must agree at their public boundary."""

import unittest

from core import FIELD_LABELS, format_offer, validate_fields
from load_parser import parse_dat_text


SAMPLE = """Ashville, OH (17)
Charlotte, NC
8/24/2026 08:00 - 14:00
8/25/2026 08:00
10,000 lb
Commodity: Dry Goods
420 miles
Rate
Total $1400
(616) 555-0140"""


class BackendContractTests(unittest.TestCase):
    def test_complete_recognized_load_validates_and_preserves_offer_template(self):
        fields = parse_dat_text(SAMPLE)
        self.assertEqual(set(fields), (set(FIELD_LABELS) - {"max_rate"}) | {"reference_id"})
        self.assertTrue(all(isinstance(value, str) for value in fields.values()))
        fields["max_rate"] = "1500"
        self.assertEqual(validate_fields(fields), {})
        self.assertEqual(
            format_offer(fields),
            "Load Offer :\n"
            "PU: Ashville, OH- Monday  @8AM to 2PM\n"
            "DEL: Charlotte, NC - Tuesday @8AM\n"
            "Weight: 10,000 lb\n"
            "Commodity: Dry Goods\n"
            "DH: 17 miles\n"
            "Loaded Miles : 420\n"
            "Total Miles : 437\n"
            "Rate : $1400 - Max Rate is $1500",
        )

    def test_unrecognized_details_remain_explicit_draft_placeholders(self):
        fields = parse_dat_text("Atlanta, GA\nColumbus, GA\n$1400")
        fields["max_rate"] = "1500"
        self.assertEqual(fields["del_time"], "")
        errors = validate_fields(fields)
        self.assertIn("del_time", errors)
        self.assertIn("pu_day", errors)
        draft = format_offer(fields)
        self.assertIn("DEL: Columbus, GA - ___ @___", draft)
        self.assertIn("Rate : $1400 - Max Rate is $1500", draft)

    def test_empty_recognition_has_no_valid_complete_fields(self):
        fields = parse_dat_text("")
        self.assertEqual(set(validate_fields(fields)), set(FIELD_LABELS))
        draft = format_offer(fields)
        self.assertIn("Max Rate is $___", draft)
        self.assertIn("PU: ___- ___  @___", draft)

    def test_optional_reference_id_does_not_block_an_otherwise_complete_offer(self):
        fields = parse_dat_text(SAMPLE + "\nReference ID: AB-123C")
        fields["max_rate"] = "1500"
        self.assertEqual(fields["reference_id"], "AB-123C")
        self.assertEqual(validate_fields(fields), {})
        self.assertNotIn("Reference", format_offer(fields))

    def test_parser_clock_qualifiers_and_short_windows_validate(self):
        for text, expected in (("After 1400", "After 2PM"), ("By 0900", "By 9AM"),
                               ("8-10 AM", "8AM to 10AM"), ("1-4 PM", "1PM to 4PM")):
            with self.subTest(text=text):
                fields = parse_dat_text(SAMPLE.replace("08:00 - 14:00", text))
                fields["max_rate"] = "1500"
                self.assertEqual(fields["pu_time"], expected)
                self.assertEqual(validate_fields(fields), {})


if __name__ == "__main__":
    unittest.main()


def test_conflicting_explicit_deadhead_requires_review():
    text = "Pickup: Atlanta, GA\nDelivery: Columbus, OH\nDeadhead: 17 mi\nDeadhead: 35 mi\nLoaded Miles: 400 mi"
    assert parse_dat_text(text)['deadhead'] == ''
    assert parse_dat_text(text.replace('35 mi', '17 mi'))['deadhead'] == '17'
