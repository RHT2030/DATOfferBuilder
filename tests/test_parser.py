"""Parser regressions from the November 2026 executable audit.

These use OCR text directly, so no screenshot, OCR engine, GUI or clipboard is
needed. The injected date keeps year inference deterministic.
"""

import datetime
import unittest

from load_parser import FIELDS, date_string_to_weekday, parse_dat_insights, parse_dat_text


TODAY = datetime.date(2026, 8, 1)


def parse(text):
    return parse_dat_text(text, today=TODAY)


class ParserTests(unittest.TestCase):
    def test_returns_exactly_the_declared_text_fields(self):
        result = parse("")
        self.assertEqual(set(result), set(FIELDS))
        self.assertEqual(set(result.values()), {""})
        self.assertNotIn("max_rate", result)

    def test_labeled_stops_override_broker_and_allow_same_city(self):
        result = parse("Broker: Chicago, IL\nPickup: Atlanta, GA\nDelivery: Columbus, GA")
        self.assertEqual((result["pu_location"], result["del_location"]),
                         ("Atlanta, GA", "Columbus, GA"))
        result = parse("PU: Atlanta, GA\nDEL: Atlanta, GA\nCompany: Nashville, TN")
        self.assertEqual((result["pu_location"], result["del_location"]),
                         ("Atlanta, GA", "Atlanta, GA"))

    def test_header_count_is_not_deadhead_and_phone_is_ignored(self):
        result = parse("Loads (126)\nAtlanta, GA (17)\nColumbus, GA\n386 mi\n(616) 555-0140")
        self.assertEqual((result["deadhead"], result["miles"]), ("17", "386"))

    def test_pickup_repeat_can_supply_deadhead(self):
        result = parse("Savannah, GA\nCleveland, TN\n(139)\nO Savannah, GA (139)")
        self.assertEqual(result["deadhead"], "139")

    def test_explicit_deadhead_and_loaded_mileage_can_be_equal(self):
        result = parse("Atlanta, GA (17)\nColumbus, GA\nLoaded miles: 17 mi")
        self.assertEqual((result["deadhead"], result["miles"]), ("17", "17"))
        result = parse("Deadhead: 1,234 mi\n386 mi")
        self.assertEqual((result["deadhead"], result["miles"]), ("1234", "386"))

    def test_loaded_mileage_precedes_unrelated_larger_radius(self):
        result = parse("Loaded miles: 386 mi\nDriver must be within 500 mi")
        self.assertEqual(result["miles"], "386")
        self.assertEqual(parse("Trip\n1.386 mi")["miles"], "1386")

    def test_total_skips_weight_even_if_weight_is_large(self):
        self.assertEqual(parse("Total weight: 43,000 pounds\nRate\nTotal $1,200")["rate"], "1200")
        self.assertEqual(parse("Total\n430,000 lbs\n$1,200")["rate"], "1200")

    def test_market_total_and_range_are_never_offered_rate(self):
        self.assertEqual(parse("MARKET RATES\nTotal\n$1,200")["rate"], "")
        self.assertEqual(parse("Total\n$1,000 - $1,500")["rate"], "")

    def test_total_handles_bare_and_dot_thousands_without_per_mile_price(self):
        for total in ("Total\n1,200", "Total\n$1.200", "Total\nVIEW ROUTE\n$1,200"):
            with self.subTest(total=total):
                self.assertEqual(parse("Rate\n" + total + "\nRate / mile\n$3.10\n"
                                       "MARKET RATES\nSPOT RATE\n$1,200")["rate"], "1200")

    def test_price_and_year_are_not_appointments(self):
        result = parse("Atlanta, GA (17)\nColumbus, GA\n$1400")
        self.assertEqual((result["rate"], result["pu_time"], result["del_time"]),
                         ("1400", "", ""))
        result = parse("8/24/2027\n8/25/2027")
        self.assertEqual((result["pu_day"], result["del_day"]), ("Tuesday", "Wednesday"))
        self.assertEqual((result["pu_time"], result["del_time"]), ("", ""))

    def test_next_delivery_date_does_not_give_pickup_its_time(self):
        result = parse("Aug 24\nAug 25 14:00")
        self.assertEqual((result["pu_time"], result["del_time"]), ("", "2PM"))
        result = parse("Pickup: Atlanta, GA\nDelivery: Columbus, GA Aug 25 14:00")
        self.assertEqual((result["pu_day"], result["pu_time"], result["del_day"], result["del_time"]),
                         ("", "", "Tuesday", "2PM"))

    def test_same_day_and_same_line_dates_keep_both_appointments(self):
        result = parse("Atlanta, GA (17)\nAug 24 08:00\nColumbus, GA\nAug 24 14:00")
        self.assertEqual((result["pu_day"], result["pu_time"], result["del_day"], result["del_time"]),
                         ("Monday", "8AM", "Monday", "2PM"))
        result = parse("Aug 24 08:00 Aug 25 14:00")
        self.assertEqual((result["pu_day"], result["pu_time"], result["del_day"], result["del_time"]),
                         ("Monday", "8AM", "Tuesday", "2PM"))

    def test_duplicate_representation_of_one_date_does_not_invent_delivery(self):
        result = parse("Atlanta, GA\nAug 24 08:00\n8/24 08:00\nColumbus, GA")
        self.assertEqual((result["pu_day"], result["pu_time"]), ("Monday", "8AM"))
        self.assertEqual((result["del_day"], result["del_time"]), ("", ""))

    def test_military_window_and_dotted_meridiem(self):
        result = parse("Kingsport, TN\nAug 27\n0800-1400\nUhrichsville, OH\n0600")
        self.assertEqual((result["pu_time"], result["del_time"]), ("8AM to 2PM", "6AM"))
        self.assertEqual(parse("Aug 24 03:30 p.m.")["pu_time"], "3:30PM")

    def test_invalid_clock_values_are_blank(self):
        result = parse("Aug 24 24:30 8:99 29:00")
        self.assertEqual(result["pu_time"], "")

    def test_weekday_year_inference_has_explicit_clock(self):
        self.assertEqual(date_string_to_weekday("Aug 24", today=datetime.date(2026, 8, 1)), "Monday")
        self.assertEqual(date_string_to_weekday("Aug 24", today=datetime.date(2027, 3, 1)), "Tuesday")
        self.assertEqual(date_string_to_weekday("2/30/2027", today=TODAY), "")

    def test_unscoped_multiple_loads_do_not_mix_route_rate_and_appointments(self):
        result = parse("Atlanta, GA\nColumbus, GA\nAug 24 0800\n$1400\n"
                       "Dallas, TX\nAustin, TX\nAug 25 1400\n$2000\nReference ID OTHER-2")
        self.assertEqual(set(result.values()), {""})

    def test_selected_posting_scopes_all_fields_before_other_results(self):
        result = parse("Search: Dallas, TX\nSelected Load\nAtlanta, GA (17)\nAug 24 After 1400\n"
                       "Columbus, GA\nAug 25 By 0900\nTotal $1400\nReference ID ABC-7\n"
                       "Other Results\nAustin, TX\nHouston, TX\nAug 26 0800\nTotal $2500")
        self.assertEqual((result['pu_location'], result['del_location'], result['rate'], result['reference_id']),
                         ('Atlanta, GA', 'Columbus, GA', '1400', 'ABC-7'))
        self.assertEqual((result['pu_day'], result['pu_time'], result['del_day'], result['del_time']),
                         ('Monday', 'After 2PM', 'Tuesday', 'By 9AM'))

    def test_true_posting_labels_exclude_search_result_rate_and_mileage(self):
        result = parse("Search results\nFreight load / $1,850\nDistance 777 mi\n"
                       "Pickup: Atlanta, GA\nDelivery: Columbus, OH\nLoaded miles: 241 mi\n"
                       "Rate: $1,300\nMarket Rates\nSpot Rate $1,950")
        self.assertEqual((result['pu_location'], result['del_location'], result['miles'], result['rate']),
                         ('Atlanta, GA', 'Columbus, OH', '241', '1300'))

    def test_true_posting_labels_exclude_origin_and_destination_search_controls(self):
        result = parse("Search filters\nOrigin: Atlanta, GA\nDestination: Columbus, OH\n"
                       "Date Range: Nov 20 - Nov 22\nPickup: Dallas, TX\nDelivery: Houston, TX\n"
                       "Nov 21 0800-1400\nNov 22 0900-1200\nLoaded miles: 240 mi\nRate: $1,300")
        self.assertEqual((result['pu_location'], result['del_location'], result['miles'], result['rate']),
                         ('Dallas, TX', 'Houston, TX', '240', '1300'))
        self.assertEqual((result['pu_day'], result['pu_time'], result['del_day'], result['del_time']),
                         ('Saturday', '8AM to 2PM', 'Sunday', '9AM to 12PM'))

    def test_unique_labeled_posting_can_be_scoped_among_other_routes(self):
        result = parse("Dallas, TX\nAustin, TX\nTotal $2500\nPickup: Atlanta, GA\nAug 24 0800\n"
                       "Delivery: Columbus, GA\nAug 25 1400\nTotal $1400\nReference ID A7B\n"
                       "Houston, TX\nSan Antonio, TX\nTotal $2000")
        self.assertEqual((result['pu_location'], result['del_location'], result['rate'], result['reference_id']),
                         ('Atlanta, GA', 'Columbus, GA', '1400', 'A7B'))
        self.assertEqual((result['pu_time'], result['del_time']), ('8AM', '2PM'))

    def test_multiple_labeled_postings_and_conflicting_rates_stay_blank(self):
        result = parse("Pickup: Atlanta, GA\nDelivery: Columbus, GA\nTotal $1400\n"
                       "Pickup: Dallas, TX\nDelivery: Austin, TX\nTotal $2500")
        self.assertEqual(set(result.values()), {""})
        for text in ("Total $1400\nTotal $2500", "$1400\n$2500"):
            self.assertEqual(parse(text)['rate'], '')
        repeated_route = parse("Atlanta, GA\nColumbus, GA\nAug 24 0800\n$1400\n"
                               "Atlanta, GA\nColumbus, GA\nAug 25 1400\n$2500")
        self.assertEqual(set(repeated_route.values()), {""})

    def test_expanded_trip_without_calculator_scopes_the_route(self):
        result = parse("Search: Dallas, TX\nTrip\nAtlanta, GA\nAug 24 0800\nColumbus, GA\n"
                       "Aug 25 1400\nCommodity: Dry Goods\nTotal $1400\nAustin, TX\nHouston, TX\nTotal $2500")
        self.assertEqual((result['pu_location'], result['del_location'], result['rate'], result['commodity']),
                         ('Atlanta, GA', 'Columbus, GA', '1400', 'Dry Goods'))

    def test_qualifiers_and_unambiguous_shared_meridiem_are_preserved(self):
        for text, expected in (("After 1400", "After 2PM"), ("By 0900", "By 9AM"),
                               ("8-10 AM", "8AM to 10AM"), ("1-4 PM", "1PM to 4PM"),
                               ("From 1-4 PM", "From 1PM to 4PM"), ("11-2 PM", "")):
            with self.subTest(text=text):
                result = parse("Pickup: Atlanta, GA\nAug 24 " + text + "\nDelivery: Columbus, GA")
                self.assertEqual(result['pu_time'], expected)

    def test_accented_cities_and_explicit_relative_stop_days(self):
        result = parse("Pickup: Montréal, QC\nToday 8-10 AM\nDelivery: Québec, QC\nTomorrow By 1400")
        self.assertEqual((result['pu_location'], result['del_location']), ('Montréal, QC', 'Québec, QC'))
        self.assertEqual((result['pu_day'], result['pu_time'], result['del_day'], result['del_time']),
                         ('Today', '8AM to 10AM', 'Tomorrow', 'By 2PM'))

    def test_reference_id_requires_one_explicit_label(self):
        for text, expected in (("Reference ID: AB12C", "AB12C"), ("Ref #: ABC-123", "ABC-123"),
                               ("Reference Number\nA9B-7", "A9B-7"), ("Commodity: Machinery Reference ID: AX7", "AX7"),
                               ("ABC123", ""), ("Reference ID: -", ""), ("Reference ID: N/A", ""),
                               ("Reference ID A1\nReference ID B2", ""), ("Reference ID\nContact", ""),
                               ("Broker Reference ID AB17", "")):
            with self.subTest(text=text):
                self.assertEqual(parse(text)['reference_id'], expected)

    def test_malformed_calculator_amounts_and_leap_year_rollover(self):
        result = parse("RATE CALCULATOR\nPosted rate $1.200.50\nLoaded miles\n")
        self.assertEqual(result["rate"], "")
        self.assertEqual(result["miles"], "")
        self.assertEqual(date_string_to_weekday("Feb 29", today=datetime.date(2027, 11, 16)), "Tuesday")
        self.assertEqual(date_string_to_weekday("Feb 29", today=datetime.date(2026, 11, 16)), "")
        nl = parse("Pickup: St. John's, NL\nDelivery: Halifax, NS")
        self.assertEqual((nl["pu_location"], nl["del_location"]), ("St. John'S, NL", "Halifax, NS"))

    def test_parse_dat_insights_extracts_equipment_contacts_and_alerts(self):
        raw = (
            "Trip\nAtlanta, GA\nDallas, TX\n"
            "Equipment\nFull\nVan\n53 ft\n"
            "Contact: (404) 555-0134 dispatch@example.com support@dat.com\n"
            "COMMENTS\nTeam required, TWIC & Hazmat, driver assist, our team appreciates updates\n"
            "MARKET RATES"
        )
        insights = parse_dat_insights(raw, layout={"equipment": ["Full", "53 ft", "Van"]})
        self.assertEqual(insights["equipment"], "Full · 53 ft · Van")
        self.assertEqual(insights["phones"], ["(404) 555-0134"])
        self.assertEqual(insights["emails"], ["dispatch@example.com"])
        self.assertIn("Hazmat", insights["alerts"])
        self.assertIn("Team", insights["alerts"])
        self.assertIn("TWIC", insights["alerts"])
        self.assertIn("Driver Assist", insights["alerts"])

        benign = parse_dat_insights("COMMENTS\nCall our team for details\nMARKET RATES")
        self.assertEqual(benign["alerts"], [])


if __name__ == "__main__":
    unittest.main()
