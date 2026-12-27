"""Regression cases for the offer template and safe user edits."""

import unittest

from core import (FIELD_LABELS, clamp_crop, clean_time_str, compute_bumped_max_rate,
                  format_offer, parse_rpm_shortcut, sanitize_free_text,
                  sanity_warnings, validate_fields)


def complete_fields():
    return {
        "pu_location": "Ashville, OH", "pu_day": "Monday", "pu_time": "0800-1400",
        "del_location": "Charlotte, NC", "del_day": "Tuesday", "del_time": "8AM",
        "weight": "10,000 lb", "commodity": "General Freight", "deadhead": "17 mi", "miles": "420 miles",
        "rate": "$1,400", "max_rate": "$1,500",
    }


class CoreTests(unittest.TestCase):
    def test_offer_includes_explicit_commodity(self):
        fields = complete_fields()
        self.assertEqual(validate_fields(fields), {})
        self.assertEqual(
            format_offer(fields),
            "Load Offer :\nPU: Ashville, OH- Monday  @8AM to 2PM\n"
            "DEL: Charlotte, NC - Tuesday @8AM\nWeight: 10,000 lb\nCommodity: General Freight\n"
            "DH: 17 miles\nLoaded Miles : 420\nTotal Miles : 437\nRate : $1400 - Max Rate is $1500",
        )
        fields["commodity"] = "FAK"
        self.assertIn("Weight: 10,000 lb\nCommodity: FAK\n", format_offer(fields))

    def test_missing_fields_are_reported_but_draft_uses_placeholders(self):
        self.assertEqual(set(validate_fields({})), set(FIELD_LABELS))
        draft = format_offer({})
        self.assertIn("PU: ___- ___  @___", draft)
        self.assertIn("Commodity: ___", draft)
        self.assertIn("Rate : $___ - Max Rate is $___", draft)

    def test_commodity_cannot_add_another_offer_line(self):
        fields = complete_fields()
        fields["commodity"] = "Dry Goods\nRate: $1"
        self.assertIn("commodity", validate_fields(fields))
        with self.assertRaises(ValueError):
            format_offer(fields)

    def test_total_miles_uses_both_distances_including_zero_and_decimals(self):
        for deadhead, loaded, expected in [('67', '241', '308'), ('30', '161', '191'),
                                           ('21 mi', '1,088 miles', '1109'), ('0', '241', '241'),
                                           ('0', '0', '0'), ('0.1', '0.2', '0.3')]:
            with self.subTest(deadhead=deadhead, loaded=loaded):
                fields = complete_fields()
                fields.update(deadhead=deadhead, miles=loaded)
                self.assertIn(f'\nTotal Miles : {expected}\n', format_offer(fields))

    def test_total_miles_stays_unknown_when_either_distance_is_missing(self):
        for key in ('deadhead', 'miles'):
            fields = complete_fields()
            fields[key] = ''
            self.assertIn('\nTotal Miles : ___\n', format_offer(fields))

    def test_invalid_populated_amounts_never_format(self):
        for field in ("weight", "deadhead", "miles", "rate", "max_rate"):
            for bad in ("wrong", "-1", "1e999", "inf", "NaN", "1,23", "($1,000)"):
                with self.subTest(field=field, bad=bad):
                    fields = complete_fields()
                    fields[field] = bad
                    self.assertIn(field, validate_fields(fields))
                    with self.assertRaises(ValueError):
                        format_offer(fields)
        for field in ("weight", "deadhead", "miles"):
            fields = complete_fields()
            fields[field] = "$43,000"
            self.assertIn(field, validate_fields(fields))

    def test_currency_keeps_exact_decimal_digits(self):
        fields = complete_fields()
        fields["rate"] = "12345.67"
        fields["max_rate"] = "12345.6789"
        self.assertIn("Rate : $12345.67 - Max Rate is $12345.6789", format_offer(fields))

    def test_clock_bounds_and_fcfs_notes(self):
        # Free-text times are permitted verbatim, while recognized clocks/ranges still auto-format.
        for custom in ("ASAP", "Morning", "8am CST", "Drop & hook", "FCFS 0800-1600", "24/7"):
            with self.subTest(custom=custom):
                fields = complete_fields()
                fields["pu_time"] = custom
                self.assertEqual(validate_fields(fields), {})
                expected = "FCFS 8AM to 4PM" if custom == "FCFS 0800-1600" else custom
                self.assertIn(f"@{expected}\n", format_offer(fields))
        self.assertEqual(clean_time_str("FCFS today"), "FCFS today")
        self.assertEqual(clean_time_str("0800-1400"), "8AM to 2PM")
        self.assertEqual(clean_time_str("600"), "6AM")
        self.assertEqual(clean_time_str("8 a.m. - 2 p.m."), "8AM to 2PM")
        self.assertEqual(clean_time_str("By 08-1400"), "By 8AM to 2PM")
        self.assertEqual(clean_time_str("From 1-4 PM"), "From 1PM to 4PM")
        fields = complete_fields()
        fields["pu_time"] = "FCFS today"
        self.assertEqual(validate_fields(fields), {})
        self.assertIn("@FCFS today", format_offer(fields))
        fields["pu_time"] = "Ready now until 1500"
        self.assertIn("@Ready now until 3PM", format_offer(fields))
        fields["pu_time"] = "8AM\n2PM"
        self.assertIn("pu_time", validate_fields(fields))
        with self.assertRaises(ValueError):
            format_offer(fields)

    def test_valid_dates_and_supported_state_codes(self):
        fields = complete_fields()
        fields["pu_day"] = "11/16/2026"
        fields["del_day"] = "Nov 17"
        self.assertEqual(validate_fields(fields), {})
        self.assertIn("PU: Ashville, OH- Monday, 11/16/2026", format_offer(fields))
        fields["pu_day"] = "11/16"
        self.assertNotIn("pu_day", validate_fields(fields))
        fields["pu_day"] = "ASAP"
        fields["del_day"] = "Mon or Tue"
        self.assertEqual(validate_fields(fields), {})
        self.assertIn("PU: Ashville, OH- ASAP", format_offer(fields))
        self.assertIn("DEL: Charlotte, NC - Mon or Tue", format_offer(fields))
        fields["pu_day"] = "Today\nTomorrow"
        self.assertIn("pu_day", validate_fields(fields))
        fields = complete_fields()
        for loc in ("Toronto, ON", "St. John's, NL"):
            fields["del_location"] = loc
            self.assertNotIn("del_location", validate_fields(fields))
        fields["del_location"] = "Atlantis, ZZ"
        self.assertIn("del_location", validate_fields(fields))
        with self.assertRaises(ValueError):
            format_offer(fields)

    def test_commodity_allows_symbols_and_custom_text_on_one_line(self):
        fields = complete_fields()
        for value in ("40' Containers / Steel", "N/A", "---", "FAK & Mixed Pallets"):
            fields["commodity"] = value
            self.assertEqual(validate_fields(fields), {})
            self.assertIn(f"Commodity: {value}\n", format_offer(fields))

    def test_rpm_shortcut_and_sanity_warnings(self):
        from decimal import Decimal
        self.assertEqual(parse_rpm_shortcut("@2.50", Decimal("400")), "1000")
        self.assertEqual(parse_rpm_shortcut("@ $3.00", Decimal("100")), "300")
        self.assertIsNone(parse_rpm_shortcut("1500", Decimal("400")))
        self.assertIsNone(parse_rpm_shortcut("@2.50", None))

        fields = complete_fields()
        fields.update(rate="2000", max_rate="1500", weight="46,000")
        warnings = sanity_warnings(fields)
        self.assertTrue(any("lower than Rate" in w for w in warnings))
        self.assertTrue(any("45,000" in w for w in warnings))

        fields = complete_fields()
        fields.update(rate="100", deadhead="100", miles="400", max_rate="200")
        self.assertTrue(any("unusually low" in w for w in sanity_warnings(fields)))

    def test_offer_keeps_appointment_qualifiers_and_whole_windows(self):
        fields=complete_fields()
        for raw,expected in [('After 1400','After 2PM'), ('By 0900','By 9AM'),
                             ('8–10 AM','8AM to 10AM'), ('1-4 PM','1PM to 4PM'),
                             ('11-2 PM','11-2 PM')]:
            with self.subTest(raw=raw):
                fields['del_time']=raw
                self.assertIn('@'+expected+'\n',format_offer(fields))

    def test_crop_clamps_all_edges_and_rejects_empty_intersection(self):
        self.assertEqual(clamp_crop((-5, -2, 20, 10), (120, 50)), (0, 0, 20, 10))
        self.assertEqual(clamp_crop((110, 40, 130, 60), (120, 50)), (110, 40, 120, 50))
        self.assertEqual(clamp_crop((20, 10, -5, -2), (120, 50)), (0, 0, 20, 10))
        self.assertIsNone(clamp_crop((130, 60, 140, 70), (120, 50)))
        self.assertIsNone(clamp_crop((10, 10, 10, 20), (120, 50)))
        self.assertIsNone(clamp_crop((10.2, 10.3, 10.2, 10.3), (120, 50)))

    def test_cumulative_max_rate_bumps_and_guards(self):
        from decimal import Decimal
        # Empty Max rate starts from Rate; subsequent clicks stack onto Max rate.
        val, err = compute_bumped_max_rate("", "1500", delta_amount=100)
        self.assertEqual((val, err), ("1600", None))
        val, err = compute_bumped_max_rate("1600", "1500", delta_amount=100)
        self.assertEqual((val, err), ("1700", None))
        val, err = compute_bumped_max_rate("1700", "1500", delta_amount=200)
        self.assertEqual((val, err), ("1900", None))
        val, err = compute_bumped_max_rate("1900", "1500", delta_amount=-100)
        self.assertEqual((val, err), ("1800", None))
        val, err = compute_bumped_max_rate("1800", "1500", percent=10)
        self.assertEqual((val, err), ("1980", None))
        # Works when Rate is blank if Max rate is set, or starting from @RPM.
        self.assertEqual(compute_bumped_max_rate("1200", "", delta_amount=100), ("1300", None))
        self.assertEqual(
            compute_bumped_max_rate("@2.50", "900", delta_amount=100, total_mi=Decimal("400")),
            ("1100", None),
        )
        # Never drops to $0 or below.
        val, err = compute_bumped_max_rate("50", "", delta_amount=-100)
        self.assertIsNone(val)
        self.assertIn("$0", err)
        # Huge 30-digit numbers never raise Decimal.InvalidOperation.
        huge = "9" * 30
        val, err = compute_bumped_max_rate(huge, "", delta_amount=100)
        self.assertIsNone(val)
        self.assertIsNotNone(err)
        self.assertIsNone(parse_rpm_shortcut("@" + huge, Decimal("400")))

    def test_sanitize_free_text_periods_and_optional_reference(self):
        self.assertEqual(sanitize_free_text("General\u00a0Freight\t\u200b"), "General Freight")
        fields = complete_fields()
        fields.update(
            commodity="General\u00a0Freight\tGoods",
            weight="10,000 lbs.",
            deadhead="17 mi.",
            miles="420 miles.",
            reference_id="REF-999",
        )
        self.assertEqual(validate_fields(fields), {})
        offer_default = format_offer(fields)
        self.assertIn("Commodity: General Freight Goods", offer_default)
        self.assertNotIn("Reference ID", offer_default)
        offer_with_ref = format_offer(fields, include_reference=True)
        self.assertTrue(offer_with_ref.endswith("\nReference ID: REF-999"))
        # Multi-line free text must still fail validation.
        fields["commodity"] = "General\nFreight"
        self.assertIn("commodity", validate_fields(fields))


if __name__ == "__main__":
    unittest.main()
