"""Synthetic OCR layout and rate calculator cases."""
import datetime

import pytest

from load_parser import parse_dat_text


TODAY = datetime.date(2026, 11, 16)


@pytest.mark.parametrize('rows, expected', [
    ('Posted rate $1,200\nDeadhead to pickup 51\nLoaded miles 256', ('256', '51', '1200')),
    ('Posted rate\n$1,200\nDeadhead to pickup\n51\nmi\nLoaded miles\n256\nmi', ('256', '51', '1200')),
    ('Posted rate\nDeadhead to pickup\n0\nLoaded miles\n256', ('256', '0', '')),
    ('Posted rate\nDeadhead to pickup\n51\nLoaded miles', ('', '51', '')),
    ('Deadhead to pickup\n51\n307 mi [+51 DH-OI', ('', '51', '')),
    ('Loaded miles\n256\nLoaded miles\n260\nDeadhead to pickup\n51', ('', '51', '')),
    ('Loaded miles\n256\nDeadhead to pickup\n51\n999 mi [+51 DH-OI', ('', '51', '')),
    ('Posted rate\n$1,200\nPosted rate\n$1,300\nLoaded miles\n256', ('256', '', '')),
])
def test_alternate_calculator_reads_only_unambiguous_labeled_rows(rows, expected):
    fields = parse('Search: Atlanta, GA\nColumbus, GA\nRATE CALCULATOR\n' + rows
                   + '\nMARKET RATES\nLoaded miles\n999\nPosted rate\n$980')
    assert (fields['miles'], fields['deadhead'], fields['rate']) == expected
    assert fields['pu_location'] == fields['del_location'] == ''


@pytest.mark.parametrize('rows, expected', [
    ('Posted rate\nVIEW ROUTE\n$1,450', '1450'),
    ('Posted rate\nVIEW ROUTE\nDeadhead to pickup\n85\nTotal Pay\n$1,450', '1450'),
    ('Posted rate\n-\nTotal Pay\n$1,450', '1450'),
    ('Posted rate\nVIEW ROUTE\n$1,450\nTotal Pay\n$1,450', '1450'),
    ('Posted rate\n$1,450\nTotal Pay\n$1,500', ''),
    ('Posted rate\nVIEW ROUTE\n$1,450\nPosted rate\n$1,500', ''),
    ('Posted rate\nVIEW ROUTE\n25', ''),
    ('Posted rate 25', '25'),
    ('Posted rate $12\nTotal Pay\n$12', '12'),
    ('Posted rate\n25\nTotal Pay\n30', ''),
    ('Posted rate\n$2.19/mi\nTotal Pay\n-', ''),
    ('Posted rate\nVIEW ROUTE\nDeadhead to pickup\n85\nRate / Mile + DH-O\n$2.19/mi', ''),
    ('Posted rate\n-\nTotal Pay\n-\nSPOT RATE\n$1,450', ''),
])
def test_calculator_posted_rate_controls_and_total_pay_fallback(rows, expected):
    fields = parse('RATE CALCULATOR\n' + rows + '\nMARKET RATES\nSPOT RATE\n$1,220')
    assert fields['rate'] == expected


@pytest.mark.parametrize('pickup, delivery, comments, expected', [
    ('Nov 20\n0800-1430', 'Nov 21\n0600-1500', '',
     ('Nov 20', '8AM to 2:30PM', 'Nov 21', '6AM to 3PM')),
    ('11/20/2026', '2026-11-21\n7 a.m.-3 p.m.', '',
     ('11/20/2026', '', '2026-11-21', '7AM to 3PM')),
    ('Wednesday\nready now', '', '', ('Wednesday', 'Ready now', '', '')),
    ('Nov 18\nready now', '', 'open shipping until 1500, deliver 0700-1500',
     ('Nov 18', 'Ready now until 3PM', '', '7AM to 3PM')),
    ('Nov 18\nready now', '', 'Delivery\nNov 19\n0700-1500',
     ('Nov 18', 'Ready now', 'Nov 19', '7AM to 3PM')),
    ('Nov 18', '', 'Pickup Nov 18 0800-1400; Delivery Nov 19 0700-1500',
     ('Nov 18', '8AM to 2PM', 'Nov 19', '7AM to 3PM')),
    ('Nov 18', '', 'Office hours 0700-1500, call by Nov 20', ('Nov 18', '', '', '')),
    ('Nov 18', '', 'Delivery\n0700-1500\nOffice hours 0900-1700\nNov 20',
     ('Nov 18', '', '', '7AM to 3PM')),
    ('Nov 18', '', 'Pickup / Delivery 0700-1500', ('Nov 18', '', '', '')),
    ('Nov 18\nready now', 'Nov 19\n0700-1500', 'Delivery 0800-1600',
     ('Nov 18', 'Ready now', 'Nov 19', '')),
    ('Nov 18\nready now', '', 'Pickup 0800-1500', ('Nov 18', '', '', '')),
    ('Nov 18\nready now', '', 'shipping until 1500\nshipping until 1600', ('Nov 18', '', '', '')),
    ('Nov 18', 'Nov 19', 'Delivery Nov 20', ('Nov 18', '', '', '')),
    ('Nov 18', '', 'open shipping until 1500', ('Nov 18', '', '', '')),
])
def test_calculator_schedules_stay_with_their_stop(pickup, delivery, comments, expected):
    text = ('Trip\nGreensboro, NC (85)\n' + pickup + '\nNashville, TN\n' + delivery
            + '\nRATE CALCULATOR\nPosted rate\n$1,450\nCOMMENTS\n' + comments
            + '\nMARKET RATES\nSPOT RATE\n$1,220')
    fields = parse(text)
    assert tuple(fields[key] for key in ('pu_day', 'pu_time', 'del_day', 'del_time')) == expected


@pytest.mark.parametrize('with_titles', [False, True])
def test_calculator_uses_spatial_panels_when_ocr_columns_are_interleaved(with_titles):
    layout = dict(
        trip=['Greensboro, NC (85)', 'Nov 18', 'ready now', 'Nashville, TN', '0700-1500', 'Nashville, TN'],
        equipment=['Load', 'Truck', 'Length', 'Weight', 'Commodity', 'Reference ID',
                   'O Use Load Values X Clear', 'Full', 'Van', '53 ft', '43,000 lbs', 'FAK', '1234567'],
        calculator=['Posted rate', 'VIEW ROUTE', '$1,450', 'Deadhead to pickup', '85', 'Loaded miles', '462', 'mi'],
    )
    if with_titles:
        layout['trip'].insert(0, 'Trip')
        layout['equipment'].insert(0, 'Equipment')
        layout['calculator'].insert(0, 'RATE CALCULATOR')
    # Search settings and interleaved raw columns cannot supply either stop's date.
    raw = 'Search: Chicago, IL\nDate Range\nNov 20\nRATE CALCULATOR\nCOMMENTS\nCall office 0900'
    fields = parse_dat_text(raw, today=TODAY, layout=layout)
    assert fields == dict(
        pu_location='Greensboro, NC', pu_day='Nov 18', pu_time='Ready now',
        del_location='Nashville, TN', del_day='', del_time='7AM to 3PM',
        weight='43,000', commodity='FAK', deadhead='85', miles='462', rate='1450', reference_id='1234567',
    )


@pytest.mark.parametrize('amount', ['12', '$12', '1450', '$1,450'])
def test_spatial_posted_rate_accepts_a_missing_currency_symbol(amount):
    layout = dict(calculator=['Posted rate', amount, 'Loaded miles', '462'])
    raw = 'RATE CALCULATOR\nPosted rate\n462\nMARKET RATES\nSPOT RATE\n$1,220'
    fields = parse_dat_text(raw, today=TODAY, layout=layout)
    assert fields['rate'] == amount.replace('$', '').replace(',', '')
    assert fields['miles'] == '462'


@pytest.mark.parametrize('total, loaded, expected', [('547', '462', '462'), ('547', '470', ''), ('999', '462', '')])
def test_spatial_calculator_checks_the_matching_raw_route_total(total, loaded, expected):
    raw = ('Trip\nGreensboro, NC (85)\nNov 18\nNashville, TN\n'
           + total + ' mi [+85 DH-O]\nRATE CALCULATOR')
    layout = dict(trip=['Trip', 'Greensboro, NC (85)', 'Nov 18', 'Nashville, TN'],
                  calculator=['Loaded miles', loaded, 'Deadhead to pickup', '85'])
    fields = parse_dat_text(raw, today=TODAY, layout=layout)
    assert fields['miles'] == expected
    assert fields['deadhead'] == '85'


def test_spatial_calculator_does_not_import_another_routes_total():
    raw = 'Trip\nAtlanta, GA (85)\nColumbus, GA\n999 mi [+85 DH-O]\nRATE CALCULATOR'
    layout = dict(trip=['Greensboro, NC (85)', 'Nov 18', 'Nashville, TN'],
                  calculator=['Loaded miles', '462', 'Deadhead to pickup', '85'])
    assert parse_dat_text(raw, today=TODAY, layout=layout)['miles'] == '462'


@pytest.mark.parametrize('date, today, expected', [
    ('Feb 29', datetime.date(2026, 11, 16), ''),
    ('Feb 29\nThursday', datetime.date(2024, 1, 1), 'Feb 29'),
    ('Jan 2\n2027-01-02\nSaturday', datetime.date(2026, 12, 30), 'Jan 2'),
])
def test_calculator_date_retention_uses_the_existing_validated_rollover(date, today, expected):
    text = 'Trip\nGreensboro, NC\n' + date + '\nNashville, TN\nRATE CALCULATOR'
    assert parse_dat_text(text, today=today)['pu_day'] == expected


def test_uncertain_trip_date_cannot_be_backfilled_from_unverified_raw_columns():
    text = ('Trip\nGreensboro, NC\nNov 18\nNashville, TN\nRATE CALCULATOR\n'
            'Trip\nNov 20\nNashville, TN\nLoaded miles\n462')
    layout = {'trip': ['Trip', 'Greensboro, NC', 'Nashville, TN'],
              'calculator': ['Loaded miles', '462']}
    fields = parse_dat_text(text, today=TODAY, layout=layout)
    assert fields['pu_day'] == fields['del_day'] == ''


@pytest.mark.parametrize('pickup, delivery, expected', [
    ('Today\nAfter 1400', 'Tomorrow\nBy 0900', ('Today', 'After 2PM', 'Tomorrow', 'By 9AM')),
    ('Nov 20\n8-10 am', 'Nov 21\n1-4 pm', ('Nov 20', '8AM to 10AM', 'Nov 21', '1PM to 4PM')),
    ('Nov 20\n11-2 PM', 'Nov 21\nBy appointment', ('Nov 20', '', 'Nov 21', 'By appointment')),
])
def test_calculator_preserves_qualifiers_and_abbreviated_schedule_windows(pickup, delivery, expected):
    fields = parse('Trip\nMontréal, QC\n' + pickup + '\nQuébec, QC\n' + delivery + '\nRATE CALCULATOR')
    assert (fields['pu_location'], fields['del_location']) == ('Montréal, QC', 'Québec, QC')
    assert tuple(fields[key] for key in ('pu_day', 'pu_time', 'del_day', 'del_time')) == expected


def test_calculator_comment_continuations_keep_the_clock_qualifier():
    fields = parse('Trip\nGreensboro, NC\nNov 18\nNashville, TN\nRATE CALCULATOR\n'
                   'COMMENTS\nPickup\nAfter 1400\nDelivery\n1-4 PM\nMARKET RATES')
    assert (fields['pu_time'], fields['del_time']) == ('After 2PM', '1PM to 4PM')


@pytest.mark.parametrize('text,expected', [
    ('Commodity: Dry Goods', 'Dry Goods'),
    ('Commodity\nGeneral dry goods', 'General dry goods'),
    ('Commodity: FAK', 'FAK'),
    ('Commodity: Machinery Reference ID: 1234', 'Machinery'),
    ('Dry Goods\n42,000 lbs', ''),
    ('Commodity:\nReference ID: 1234', ''),
    ('Commodity: N/A', ''),
    ('Commodity: Unknown', ''),
    ('Commodity: Dry Goods\nCommodity: Machinery', ''),
    ('Commodity:\nCONTACT INFORMATION\nexample@example.com', ''),
])
def test_only_explicit_unambiguous_commodity(text, expected):
    assert parse_dat_text(text, today=TODAY)['commodity'] == expected


@pytest.mark.parametrize('text,expected', [
    ('308 mi [+67 DH-O]\n308 mi total', ''),
    ('Trip 241 mi\nDeadhead: 67 mi\n308 mi total', '241'),
    ('Loaded miles: 161 mi\n191 mi [+30 DH-O]', '161'),
    ('Trip\n1088 mi\n1109 mi total', '1088'),
    ('Trip 241 mi\nTrip 250 mi\n308 mi total', ''),
])
def test_combined_miles_never_become_loaded_miles(text, expected):
    assert parse_dat_text(text, today=TODAY)['miles'] == expected


@pytest.mark.parametrize('text, expected', [
    ('Trip 14 mi\nDeadhead Origin 0 mi\nTotal Pay $150\n14 mi total', ('14', '0', '150')),
    ('Trip\n14 mi\nDeadhead Origin\n5 mi\nTotal Pay\n$150\n19 mi total', ('14', '5', '150')),
    ('Trip\nDeadhead Origin\n1642 mi total\n1599 mi\n43 mi', ('1599', '43', '')),
    ('Trip\nDeadhead Origin\nTotal Pay\nRate / mile + DH-O\n19 mi total\n14 mi\n5 mi\n$2.420', ('14', '5', '')),
    ('Trip\nDeadhead Origin\nTotal Pay\n19 mi total\n14 mi\n5 mi\n12 mi\n7 mi', ('', '', '')),
])
def test_reads_calculation_panel_independently_of_route_and_pay(text, expected):
    fields = parse('Search: Atlanta, GA\nColumbus, GA\nRATE PER MILE CALCULATION\n' + text + '\nMARKET RATES\n$3022')
    assert (fields['miles'], fields['deadhead'], fields['rate']) == expected
    assert fields['pu_location'] == fields['del_location'] == ''


def parse(text):
    return parse_dat_text(text, today=TODAY)


@pytest.mark.parametrize('text', ['19 mi [+5 DH-OI]', 'Deadhead Origin\n5 mi', 'Total miles:\n19 mi'])
def test_unlabeled_trip_never_backfills_from_other_distance(text):
    assert parse(text)['miles'] == ''
