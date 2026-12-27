"""Conservative, offline extraction of DAT load-offer fields.

Uncertain source text stays blank so the dispatcher can correct it.  This
module deliberately has no UI or OCR dependencies.
"""

from __future__ import annotations

import datetime as _dt
import re
from dataclasses import dataclass


FIELDS = (
    "pu_location", "pu_day", "pu_time", "del_location", "del_day",
    "del_time", "weight", "commodity", "deadhead", "miles", "rate",
    "reference_id",
)
STATES = set(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS "
    "MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV "
    "WI WY DC ON QC MB BC AB SK NS NB PE NL NT YT NU".split()
)
PHONE = re.compile(r"\(\d{3}\)\s*\d{3}[-.\s]?\d{4}|\b\d{3}[-.\s]\d{3}[-.\s]\d{4}")
CITY = re.compile(r"([^\W\d_](?:[^\W\d_]|[ .'’\-]){1,48}?)\s*,\s*([A-Z0]{2})\b")
DATE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}\b|\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+"
    r"\d{1,2}(?:st|nd|rd|th)?\b|\b\d{1,2}/\d{1,2}(?:/\d{2,4})?\b", re.I,
)
WEEKDAY = re.compile(
    r"\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday|"
    r"Mon|Tue|Tues|Wed|Thu|Thur|Thurs|Fri|Sat|Sun)\b", re.I,
)
AMOUNT = r"(?:\d{1,3}(?:[,.]\d{3})+|\d{1,6})(?:\.\d{1,2})?"
MILES = re.compile(rf"(?<![\d.,])({AMOUNT})\s*(?:miles?|mi)\b", re.I)
WEIGHT = re.compile(rf"(?<![\d.,])({AMOUNT})\s*(?:lbs?|pounds?)\b", re.I)
MONEY = re.compile(rf"\$\s*({AMOUNT})(?![\d.,])")
BARE = re.compile(rf"(?<![\d.,$])({AMOUNT})(?![\d.,])")
MARKET = re.compile(r"\b(?:MARKET\s+RATES?|SPOT\s+RATE|CONTRACT\s+RATE|DAT\s+iQ|Powered\s+by\s+DAT)\b", re.I)
PU_LABEL = re.compile(r"\b(?:pick\s*-?\s*up|origin|pu)\b", re.I)
DEL_LABEL = re.compile(r"\b(?:deliver(?:y|ies|ed)?|destination|drop\s*-?\s*off|del)\b", re.I)
OTHER_LABEL = re.compile(r"\b(?:broker|company|contact|office|carrier|customer)\b", re.I)
DEADHEAD = re.compile(rf"\b(?:dead\s*head|dhd|dh)\b\s*[:\-]?\s*({AMOUNT})", re.I)
LOADED = re.compile(r"\b(?:loaded\s+miles?|trip\s+miles?|loaded\s+mi|distance|trip(?=\s*[:=]?\s*\d))\b", re.I)
MILE_EXCLUDE = re.compile(r"\b(?:dead\s*head|dhd|dh|within|radius|per\s+mile|rate\s*/\s*mile)\b|/\s*m[il]\b", re.I)
MILE_COUNT = r"(?:\d{1,3}(?:[,.]\d{3})+|\d{1,6})"
ROUTE_DISTANCE = re.compile(
    rf"(?<![\d.,])({MILE_COUNT})\s*(?:miles?|mi)\s*\[\s*\+\s*({MILE_COUNT})\s*DH\s*-\s*[O0](?:\s*[\]Iil1|])?(?!\w)",
    re.I,
)
COMBINED_MILES = re.compile(
    rf"\btotal\s*(?:(?:trip\s+)?(?:miles?|mi|distance)\s*)?[:=]?\s*{AMOUNT}\s*(?:miles?|mi)\b"
    rf"|\b{AMOUNT}\s*(?:miles?|mi)\s+(?:total\b(?!\s*[:=])|including\s+dead\s*head\b)"
    rf"|{ROUTE_DISTANCE.pattern}", re.I,
)
TIME = re.compile(
    r"(?<![\w$.,])(?:([01]?\d|2[0-3]):([0-5]\d)\s*([ap]\.?m\.?)?"
    r"|([01]?\d|2[0-3])\s*([ap]\.?m\.?)(?![A-Za-z])"
    r"|([01]\d|2[0-3])([0-5]\d))(?![\w.,])", re.I,
)
SHORT_TIME_RANGE = re.compile(
    r"(?<![\w$.,])([01]?\d)(?::([0-5]\d))?\s*(?:-|to)\s*"
    r"([01]?\d)(?::([0-5]\d))?\s*([ap]\.?m\.?)(?![\w,])", re.I,
)
SHORT_MILITARY_RANGE = re.compile(
    r"(?<![\w$.,])([01]\d|2[0-3])\s*(?:-|to)\s*"
    r"([01]\d|2[0-3])([0-5]\d)(?![\w.,])", re.I,
)
TIME_QUALIFIER = re.compile(
    r"\b(no\s+later\s+than|no\s+earlier\s+than|not\s+before|not\s+after|"
    r"after|by|before|until|at|from|FCFS)\s*$", re.I,
)
RELATIVE_DAY = re.compile(r"\b(?:today|tomorrow)\b", re.I)
REFERENCE_LABEL = re.compile(r"\b(?:reference|ref\.?)\s*(?:id|number|no\.?|#)\s*[:=\-]?\s*", re.I)
COMMODITY_LABEL = re.compile(r"^commodity\b\s*[:=–—-]?\s*(.*)$", re.I)
COMMODITY_BOUNDARY = re.compile(
    r"\||\b(?:reference\s+(?:id|number)|comments?)\b(?:\s*[:=]|\s|$)"
    r"|\b(?:load(?:\s+type)?|truck|length|weight|equipment(?:\s+type)?|contact(?:\s+information)?|"
    r"company|origin|destination|pick\s*up|delivery|rate|notes?)\b\s*(?:[:=]|$)"
    r"|\b(?:weight|length|rate)\s+(?=\$?\d)", re.I,
)
EQUIPMENT_LABELS = ("equipment", "load", "truck", "length", "weight", "commodity", "reference id")
RATE_CALCULATION = re.compile(r"rate\s+(?:per\s+mile\s+calculation|calculator)\s*:?", re.I)
TRIP_DISTANCE = re.compile(rf"({MILE_COUNT})\s*(?:miles?|mi)", re.I)
LABELED_DISTANCE = re.compile(rf"({MILE_COUNT})(?:\s*(?:miles?|mi))?", re.I)
TOTAL_DISTANCE = re.compile(rf"({MILE_COUNT})\s*(?:miles?|mi)\s+total", re.I)
STATE_LINE = re.compile(r"([A-Z0]{2})(?:\s*\(\s*\d{1,6}\s*\))?")
NO_VALUE = re.compile(r"[-–—−]+")


@dataclass(frozen=True)
class _Place:
    index: int
    start: int
    value: str
    role: str | None


@dataclass(frozen=True)
class _DateEvent:
    index: int
    start: int
    end: int
    day: str
    role: str
    key: tuple[int, int, int | None] | None


def _number(value: str) -> str:
    """Read OCR dots between groups of three as thousands separators."""
    value = value.strip().replace(",", "")
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", value):
        value = value.replace(".", "")
    return value


def _integer(value: str) -> str:
    value = _number(value)
    return str(int(value)) if value.isdigit() else ""


def _role(line: str) -> str | None:
    pu, delivery = PU_LABEL.search(line), DEL_LABEL.search(line)
    if pu and not delivery:
        return "pu"
    if delivery and not pu:
        return "del"
    return None


def _places(lines: list[str]) -> list[_Place]:
    result = []
    for index, line in enumerate(lines):
        for match in CITY.finditer(line):
            state = match.group(2).replace("0", "O")
            if state not in STATES:
                continue
            city = match.group(1).strip(" .,-'")
            # A pin can resemble a letter, but compass initials belong to the city.
            city = re.sub(r"^(?![NSEW]\s)[^\W\d_]\s+(?=[^\W\d_])", "", city, flags=re.I)
            city = re.sub(
                r"^(?:pickup|pick\s*-?\s*up|origin|pu|delivery|deliver|"
                r"destination|drop\s*-?\s*off|del)\s*[:\-]?\s*", "", city, flags=re.I,
            )
            if not city or city.lower() in {"us", "usa", "united states"}:
                continue
            prefix = line[:match.start()]
            role = _role(prefix) or _role(line[:match.end()])
            if OTHER_LABEL.search(prefix) and role is None:
                continue
            result.append(_Place(index, match.start(), f"{city.title()}, {state}", role))
    return result


def _route(places: list[_Place]) -> tuple[_Place | None, _Place | None]:
    pu = next((p for p in places if p.role == "pu"), None)
    delivery = next((p for p in places if p.role == "del"), None)
    if pu is None:
        pu = next((p for p in places if p.role != "del"), None)
    if delivery is None and pu is not None:
        delivery = next(
            (p for p in places if p.role != "pu" and p.value != pu.value
             and (p.index, p.start) > (pu.index, pu.start)), None,
        )
    return pu, delivery


def _posting_scope(lines: list[str]) -> list[str]:
    """Use a single posting boundary, never choose the first of several loads."""
    selected = [index for index, line in enumerate(lines) if re.fullmatch(
        r"(?:selected\s+(?:load|posting|result)|(?:load|posting)\s+details)\s*:?", line, re.I,
    )]
    if len(selected) > 1:
        return []
    anchored = bool(selected)
    if selected:
        lines = lines[selected[0] + 1:]
    else:
        trips = [index for index, line in enumerate(lines) if line.casefold() == "trip"
                 and len(_places(lines[index + 1:])) >= 2]
        if len(trips) > 1:
            return []
        if trips:
            start = trips[0]
            first = _places(lines[start + 1:])[0]
            # A Trip mileage label is not an expanded route heading.
            if first.index <= 1:
                lines = lines[start + 1:]
                anchored = True
    end = next((index for index, line in enumerate(lines) if MARKET.search(line)
                or re.fullmatch(r"(?:other|similar)\s+(?:loads|results)|load\s+resources", line, re.I)), len(lines))
    lines = lines[:end]
    places = _places(lines)
    pickups = [place for place in places if place.role == "pu"
               and re.match(r"^(?:pick\s*-?\s*up|pu)\b", lines[place.index], re.I)]
    deliveries = [place for place in places if place.role == "del"
                  and re.match(r"^(?:deliver(?:y|ies|ed)?|drop\s*-?\s*off|del)\b", lines[place.index], re.I)]
    posting_labels = bool(pickups and deliveries)
    if not posting_labels:
        pickups = [place for place in places if place.role == "pu"]
        deliveries = [place for place in places if place.role == "del"]
    if len(pickups) > 1 or len(deliveries) > 1:
        return []
    if pickups and deliveries:
        pu, delivery = pickups[0], deliveries[0]
        if pu.index > delivery.index:
            return []
        start = 0 if anchored or (not posting_labels and len({place.value for place in places}) <= 2) else pu.index
        later = next((place.index for place in places if place.index > delivery.index
                      and place.value not in {pu.value, delivery.value}), len(lines))
        return lines[start:later]
    if anchored and len(places) >= 2:
        first, second = places[:2]
        later = next((place.index for place in places[2:]
                      if place.value not in {first.value, second.value}), len(lines))
        return lines[:later]
    sequence = [place.value for index, place in enumerate(places)
                if index == 0 or place.value != places[index - 1].value]
    if len(sequence) >= 4:
        return []
    return lines if len(set(sequence)) <= 2 else []


def _expanded_trip(lines: list[str], end: int, *, panel: bool = False) -> tuple[int, list[str], _Place, _Place] | None:
    """Locate the expanded Trip and rejoin cities split from their state by OCR."""
    start = next((index + 1 for index in range(end - 1, -1, -1) if lines[index].casefold() == "trip"), 0 if panel else end)
    route: list[str] = []
    for line in lines[start:end]:
        state = STATE_LINE.fullmatch(line)
        if route and route[-1].endswith(',') and state and state[1].replace("0", "O") in STATES:
            joined = f'{route[-1]} {line}'
            if CITY.search(joined):
                route[-1] = joined
                continue
        route.append(line)
    stops = _places(route)
    if len(stops) > 2:
        # OCR can repeat the expanded route's destination from the map heading.
        stops = [stop for i, stop in enumerate(stops) if i == 0 or stop.value != stops[i - 1].value
                 or (stop.role and stops[i - 1].role and stop.role != stops[i - 1].role)]
    if len(stops) == 2 and (panel or stops[0].index == 0) and stops[0].index < stops[1].index:
        return start, route, stops[0], stops[1]
    return None


def _row_values(lines: list[str], label: str, value: re.Pattern[str]) -> set[str]:
    """Read values attached to a table label or on the immediately following line."""
    row = re.compile(rf"(?:{label})(?=$|[\s:=])\s*[:=]?\s*(.*)", re.I)
    matches = set()
    for index, line in enumerate(lines):
        heading = row.fullmatch(line)
        if heading is None:
            continue
        text = heading[1] or (lines[index + 1] if index + 1 < len(lines) else "")
        if match := value.fullmatch(text):
            matches.add(_number(match[1]))
    return matches


def _unique(values: set[str]) -> str:
    return next(iter(values)) if len(values) == 1 else ""


def _calculator_pay(lines: list[str], *, allow_bare: bool = False) -> set[str]:
    """Read a posted amount without crossing another row or a market heading."""
    values: set[str] = set()
    label = re.compile(r"(?:posted\s+rate|total\s+pay)\s*[:=]?\s*(.*)", re.I)
    for index, line in enumerate(lines):
        heading = label.fullmatch(line)
        if heading is None:
            continue
        value = heading[1]
        inline = bool(value)
        if not value:
            for following in lines[index + 1:]:
                if re.fullmatch(r"view\s+route", following, re.I):
                    continue
                value = following
                break
        if not value.startswith('$') and not (allow_bare or inline):
            continue
        if amount := re.fullmatch(rf"\$?\s*({AMOUNT})", value):
            number = _number(amount[1])
            try:
                if float(number) > 0:
                    values.add(number)
            except ValueError:
                continue
    return values


def _expanded_metrics(lines: list[str], route: list[str], route_deadhead: str,
                      *, spatial: bool = False) -> tuple[str, str, str]:
    """Read the calculation panel, validating grouped mileage without requiring pay."""
    posted_pay = _calculator_pay(lines, allow_bare=spatial)
    # The alternate calculator can put the unit on a separate OCR line. Only
    # values attached to an explicit mileage label may omit the unit here.
    trip_values = {v for raw_v in _row_values(lines, r"(?:trip(?:\s+miles?)?|loaded\s+miles?)", LABELED_DISTANCE) if (v := _integer(raw_v))}
    deadhead_values = {v for raw_v in _row_values(lines, r"dead\s*head(?:\s+(?:origin|to\s+pickup))?", LABELED_DISTANCE) if (v := _integer(raw_v))}
    if route_deadhead:
        deadhead_values.add(route_deadhead)
    totals = {v for line in lines if (match := TOTAL_DISTANCE.fullmatch(line)) and (v := _integer(match[1]))}
    for line in route + lines:
        for summary in ROUTE_DISTANCE.finditer(line):
            if v := _integer(summary[1]):
                totals.add(v)
            if dh := _integer(summary[2]):
                deadhead_values.add(dh)
    deadhead = _unique(deadhead_values)
    if len(totals) > 1 or len(trip_values) > 1 or len(deadhead_values) > 1:
        return deadhead, "", _unique(posted_pay)
    total = _unique(totals)
    loaded = _unique(trip_values)

    # Row-wise OCR identifies values directly. Grouped OCR separates the labels
    # from a pair of mileage rows, so that layout needs the posted total as a check.
    headings = [line.casefold().rstrip(':').rstrip() for line in lines]
    group = [heading for heading in headings if heading in {'trip', 'deadhead origin'}]
    if total and group == ['trip', 'deadhead origin']:
        pairs = set()
        grouped_pay = set()
        for index, (trip_line, dh_line) in enumerate(zip(lines, lines[1:])):
            trip = TRIP_DISTANCE.fullmatch(trip_line)
            empty = TRIP_DISTANCE.fullmatch(dh_line)
            if trip is None or empty is None:
                continue
            trip_miles, empty_miles = _integer(trip[1]), _integer(empty[1])
            if not trip_miles or not empty_miles:
                continue
            if int(trip_miles) + int(empty_miles) != int(total):
                continue
            if (loaded and trip_miles != loaded) or (deadhead and empty_miles != deadhead):
                continue
            pairs.add((empty_miles, trip_miles))
            pay_line = lines[index + 2] if index + 2 < len(lines) else ""
            # A short amount here can be a per-mile rate when Total Pay is blank.
            money = MONEY.fullmatch(pay_line)
            amounts = _amounts(pay_line) if money and not re.fullmatch(r"\d{1,2}\.\d{3}", money[1]) else []
            grouped_pay.add(amounts[0] if amounts else "")
        if len(pairs) == 1:
            deadhead, loaded = next(iter(pairs))
            if headings.count('total pay') == 1 and not posted_pay:
                posted_pay = grouped_pay
    if total and loaded and deadhead and int(loaded) + int(deadhead) != int(total):
        loaded = ""
    return deadhead, loaded, _unique(posted_pay)


def _commodity_value(line: str) -> str:
    value = COMMODITY_BOUNDARY.split(line, maxsplit=1)[0].strip(" \t:-–—")
    if (not value or len(value) > 160 or not value.isprintable()
            or not any(char.isalpha() for char in value)
            or value.casefold() in {"n/a", "na", "none", "unknown", "tbd", "not available", "not specified", "not provided"}
            or any(char in value for char in "@$=")
            or CITY.search(value) or WEIGHT.search(value) or MILES.search(value) or DATE.search(value)
            or re.search(r"\b\d+(?:\.\d+)?\s*(?:ft|feet)\b", value, re.I)
            or COMMODITY_LABEL.match(value) or MARKET.search(value)):
        return ""
    return value


def _equipment_commodity(lines: list[str]) -> str:
    """Read the Windows OCR layout where Equipment labels precede their values."""
    lines = [line for line in lines if line.casefold() != "comments"
             and not re.fullmatch(r"[^\w]*[oO]?\s*use\s+load\s+values(?:\s+.*)?", line, re.I)]
    # Windows OCR sometimes places the adjacent calculation values before the equipment values.
    if len(lines) >= 2 and all(TRIP_DISTANCE.fullmatch(line) for line in lines[:2]):
        lines = lines[2:]
        if lines and (MONEY.fullmatch(lines[0]) or NO_VALUE.fullmatch(lines[0])):
            lines = lines[1:]
    if len(lines) < 5:
        return ""
    load, truck, length, weight, commodity = lines[:5]
    if (load.casefold() not in {"full", "partial"} or not _commodity_value(truck)
            or not re.fullmatch(r"\d+(?:\.\d+)?\s*(?:ft\.?|feet|')", length, re.I)
            or not WEIGHT.fullmatch(weight)):
        return ""
    candidate = _commodity_value(commodity)
    if len(lines) >= 6 and (re.fullmatch(r"[\w-]+", lines[5]) or NO_VALUE.fullmatch(lines[5])):
        return candidate
    # Windows OCR can omit the reference-ID dash. A single trailing token
    # could instead be the reference ID for a load with no commodity.
    if len(lines) == 5 and len(re.findall(r"\b[^\W\d_]+\b", candidate)) >= 2:
        return candidate
    return ""


def _commodity(lines: list[str]) -> str:
    if len({place.value for place in _places(lines)}) > 2:
        return ""
    labels = [line.casefold().removesuffix(":").rstrip() for line in lines]
    matches = [(index, match) for index, line in enumerate(lines) if (match := COMMODITY_LABEL.match(line))]
    if len(matches) != 1:
        return ""
    index, match = matches[0]
    for equipment_labels in (EQUIPMENT_LABELS, EQUIPMENT_LABELS[1:]):
        start = index - equipment_labels.index("commodity")
        end = start + len(equipment_labels)
        if start >= 0 and tuple(labels[start:end]) == equipment_labels:
            return _equipment_commodity(lines[end:])
    value = match.group(1)
    if not value and index + 1 < len(lines):
        value = lines[index + 1]
    return _commodity_value(value)


def _reference_value(text: str) -> str:
    text = text.strip().removesuffix("\u2022").rstrip()
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/\-]{0,63}", text)
            or not any(char.isalnum() for char in text)
            or text.casefold() in {"comments", "comment", "equipment", "full", "partial", "van", "contact", "company",
                                   "rate", "origin", "destination", "pickup", "delivery", "commodity", "weight",
                                   "length", "truck", "load", "none", "unknown", "tbd", "na", "n/a"}):
        return ""
    return text


def _reference_id(lines: list[str]) -> str:
    """Read only an explicit reference label or its validated equipment row."""
    values: set[str] = set()
    labels = [line.casefold().removesuffix(":").rstrip() for line in lines]
    for index, line in enumerate(lines):
        match = REFERENCE_LABEL.search(line)
        if match is None:
            continue
        if OTHER_LABEL.search(line[:match.start()]) and _role(line) is None:
            continue
        text = line[match.end():].strip()
        grouped = False
        for equipment_labels in (EQUIPMENT_LABELS, EQUIPMENT_LABELS[1:]):
            start = index - len(equipment_labels) + 1
            if start < 0 or tuple(labels[start:index + 1]) != equipment_labels:
                continue
            grouped = True
            rows = [row for row in lines[index + 1:] if row.casefold() != "comments"
                    and not re.fullmatch(r"[^\w]*[oO]?\s*use\s+load\s+values(?:\s+.*)?", row, re.I)]
            if len(rows) >= 2 and all(TRIP_DISTANCE.fullmatch(row) for row in rows[:2]):
                rows = rows[2:]
                if rows and (MONEY.fullmatch(rows[0]) or NO_VALUE.fullmatch(rows[0])):
                    rows = rows[1:]
            if (len(rows) >= 6 and rows[0].casefold() in {"full", "partial"}
                    and _commodity_value(rows[1])
                    and re.fullmatch(r"\d+(?:\.\d+)?\s*(?:ft\.?|feet|')", rows[2], re.I)
                    and WEIGHT.fullmatch(rows[3]) and _commodity_value(rows[4])):
                text = rows[5]
            break
        if not text and not grouped and index + 1 < len(lines):
            text = lines[index + 1]
        if value := _reference_value(text):
            values.add(value)
    return _unique(values)


def _deadhead(lines: list[str], places: list[_Place], pu: _Place | None, *, allow_unlabeled: bool = True) -> str:
    explicit = {_integer(match.group(1)) for line in lines for match in DEADHEAD.finditer(line)}
    if explicit:
        return _unique(explicit)
    if pu:
        for place in places:
            if place.value != pu.value:
                continue
            match = re.search(r"\(\s*(\d{1,3})\s*\)", lines[place.index][place.start:])
            if match:
                return str(int(match.group(1)))
        if not allow_unlabeled:
            return ""
        for index in range(pu.index + 1, min(len(lines), pu.index + 3)):
            if CITY.search(lines[index]) or DATE.search(lines[index]):
                break
            match = re.fullmatch(r"\(?\s*(\d{1,3})\s*\)?", lines[index])
            if match:
                return str(int(match.group(1)))
    return ""


def _miles(lines: list[str]) -> str:
    end = next((i for i, line in enumerate(lines) if MARKET.search(line)), len(lines))
    zone = lines[:end]
    explicit_only = any(COMBINED_MILES.search(line) for line in zone)
    candidates = []
    for index, line in enumerate(zone):
        line = COMBINED_MILES.sub(" ", line)
        if MILE_EXCLUDE.search(line):
            continue
        if index > 0 and re.fullmatch(r"(?:dead\s*head(?:\s+origin)?|dh(?:-o)?|total\s+(?:miles?|distance))\s*:?", zone[index - 1], re.I):
            # In pasted OCR text a value can land below its deadhead/total label.
            continue
        labeled = bool(LOADED.search(line)) or (index > 0 and zone[index - 1].casefold() == "trip")
        if explicit_only and not labeled:
            continue
        for match in MILES.finditer(line):
            value = _integer(match.group(1))
            if value:
                candidates.append((labeled, value))
    for explicit in (True, False):
        selected = [value for label, value in candidates if label == explicit]
        if selected:
            # Conflicting values without a reliable label require review.
            return selected[0] if len(set(selected)) == 1 else ""
    return ""


def _amounts(line: str, bare: bool = False) -> list[str]:
    if re.search(r"\b(?:lbs?|pounds?|weight|miles?|mi|ft)\b|/\s*m[il]\b", line, re.I):
        return []
    if re.search(r"(?:\$\s*)?\d[\d,.]*\s*(?:-|to|–)\s*(?:\$\s*)?\d", line, re.I):
        return []
    matches = list((BARE if bare else MONEY).finditer(line))
    values = []
    for match in matches:
        if bare and any(c == "$" for c in line[max(0, match.start() - 2):match.start()]):
            continue
        value = _number(match.group(1))
        try:
            if float(value) >= 50:
                values.append(value)
        except ValueError:
            pass
    return values


def _rate(lines: list[str]) -> str:
    zone = []
    for line in lines:
        if MARKET.search(line):
            break
        zone.append(line)
    # A Total row is the strongest cue, provided it belongs to the trip
    # amount and the next row is not a weight, mileage or range.
    totals: set[str] = set()
    for index, line in enumerate(zone):
        if not re.search(r"\btota[l1i!|]\b", line, re.I):
            continue
        if re.search(r"\b(?:weight|pounds?|lbs?|miles?|mi)\b", line, re.I):
            continue
        for look in range(index, min(index + 4, len(zone))):
            target = zone[look]
            if look > index and re.search(r"\b(?:rate\s*/\s*mile|per\s+mile|market|spot|contract)\b", target, re.I):
                break
            if look > index and (CITY.search(target) or DATE.search(target)):
                break
            values = _amounts(target)
            if not values and (look == index or not re.search(r"\$", target)):
                values = _amounts(target, bare=True)
            if len(values) == 1:
                totals.add(values[0])
                break
            if len(values) > 1:
                return ""
    if totals:
        return _unique(totals)
    amounts: set[str] = set()
    for line in zone:
        if re.search(r"/\s*m[il]\b|\b(?:per\s+mile|rate\s*/\s*mile|range|spot|contract)\b", line, re.I):
            continue
        values = _amounts(line)
        if len(values) == 1:
            amounts.add(values[0])
        if len(values) > 1:
            return ""
    return _unique(amounts)


def _date_parts(value: str) -> tuple[int, int, int | None] | None:
    value = re.sub(r"(st|nd|rd|th)$", "", value.strip(), flags=re.I)
    iso = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", value)
    if iso:
        year, month, day = map(int, iso.groups())
        return month, day, year
    slash = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", value)
    if slash:
        year = slash.group(3)
        return int(slash.group(1)), int(slash.group(2)), (2000 + int(year) if len(year) == 2 else int(year)) if year else None
    month = re.fullmatch(r"([A-Za-z]+)\.?\s+(\d{1,2})", value)
    if month:
        try:
            number = _dt.datetime.strptime(month.group(1)[:3].capitalize(), "%b").month
        except ValueError:
            return None
        return number, int(month.group(2)), None
    return None


def _calendar_date(value: str, today: _dt.date | None) -> _dt.date | None:
    parts = _date_parts(value)
    if parts is None:
        return None
    month, day, year = parts
    today = today or _dt.date.today()
    try:
        date = _dt.date(year or today.year, month, day)
        if year is None and (date - today).days < -180:
            date = _dt.date(today.year + 1, month, day)
        return date
    except ValueError:
        if year is None:
            try:
                candidate = _dt.date(today.year + 1, month, day)
                if 0 <= (candidate - today).days <= 185:
                    return candidate
            except ValueError:
                return None
        return None


def date_string_to_weekday(value: str, *, today: _dt.date | None = None) -> str:
    """Infer a missing year with the original 180-day rollover rule."""
    date = _calendar_date(value, today)
    return date.strftime("%A") if date else ""


def _weekday(line: str, start: int, date: str, today: _dt.date | None) -> str:
    preceding = WEEKDAY.search(line[max(0, start - 16):start])
    if preceding:
        full = preceding.group(0).lower()
        for name in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"):
            if name.lower().startswith(full[:3]):
                return name
    return date_string_to_weekday(date, today=today)


def _time_tokens(line: str) -> list[tuple[int, str]]:
    if OTHER_LABEL.search(line) and _role(line) is None:
        return []
    masked = list(line)
    for match in DATE.finditer(line):
        masked[match.start():match.end()] = " " * len(match.group())
    for match in MONEY.finditer(line):
        masked[match.start():match.end()] = " " * len(match.group())
    for match in WEIGHT.finditer(line):
        masked[match.start():match.end()] = " " * len(match.group())
    for match in MILES.finditer(line):
        masked[match.start():match.end()] = " " * len(match.group())
    if re.search(r"\b(?:total|rate|weight|reference|load\s*id)\b", line, re.I):
        return []
    def display(hour: int, minute: int) -> str:
        clock = f"{hour % 12 or 12}"
        if minute:
            clock += f":{minute:02d}"
        return clock + ("AM" if hour < 12 else "PM")

    def qualified(start: int, value: str) -> str:
        qualifier = TIME_QUALIFIER.search(line[:start])
        if not qualifier:
            return value
        prefix = " ".join(qualifier[1].lower().split())
        prefix = {"not before": "No earlier than", "not after": "No later than", "fcfs": "FCFS"}.get(prefix, prefix.capitalize())
        return f"{prefix} {value}"

    result = []
    for match in SHORT_MILITARY_RANGE.finditer("".join(masked)):
        masked[match.start():match.end()] = " " * len(match.group())
        value = f"{display(int(match[1]), 0)} to {display(int(match[2]), int(match[3]))}"
        result.append((match.start(), qualified(match.start(), value)))
    for match in SHORT_TIME_RANGE.finditer("".join(masked)):
        masked[match.start():match.end()] = " " * len(match.group())
        start, end = int(match[1]), int(match[3])
        if not (1 <= start <= 12 and 1 <= end <= 12):
            continue
        suffix = re.sub(r"[^apm]", "", match[5].lower())
        start = start % 12 + (12 if suffix == "pm" else 0)
        end = end % 12 + (12 if suffix == "pm" else 0)
        first_minute, last_minute = int(match[2] or 0), int(match[4] or 0)
        # A shared meridiem cannot resolve an apparent backwards window.
        if (start, first_minute) > (end, last_minute):
            continue
        value = f"{display(start, first_minute)} to {display(end, last_minute)}"
        result.append((match.start(), qualified(match.start(), value)))
    for match in TIME.finditer("".join(masked)):
        if match.group(1):
            hour, minute, suffix = int(match.group(1)), int(match.group(2)), match.group(3)
        elif match.group(4):
            hour, minute, suffix = int(match.group(4)), 0, match.group(5)
        else:
            hour, minute, suffix = int(match.group(6)), int(match.group(7)), None
        suffix = re.sub(r"[^APM]", "", suffix.upper()) if suffix else ""
        if suffix and (hour < 1 or hour > 12):
            continue
        if suffix == "PM" and hour != 12:
            hour += 12
        elif suffix == "AM" and hour == 12:
            hour = 0
        result.append((match.start(), qualified(match.start(), display(hour, minute))))
    return sorted(result)


def _appointments(lines: list[str], pu: _Place | None, delivery: _Place | None,
                  today: _dt.date | None) -> tuple[str, str, str, str]:
    dates: list[_DateEvent] = []
    for index, line in enumerate(lines):
        if re.search(r"\b(?:reference|date\s+range|office|broker|company)\b", line, re.I) and _role(line) is None:
            continue
        matches = sorted(list(DATE.finditer(line)) + list(RELATIVE_DAY.finditer(line)), key=lambda match: match.start())
        for match in matches:
            relative = bool(RELATIVE_DAY.fullmatch(match.group()))
            date = ((today or _dt.date.today()) + _dt.timedelta(days=match.group().casefold() == "tomorrow")
                    if relative else _calendar_date(match.group(), today))
            day = match.group().capitalize() if relative else _weekday(line, match.start(), match.group(), today)
            if not day:
                continue
            key = (date.month, date.day, date.year) if date else None
            label = _schedule_role(line, match.start(), _role(line))
            if label is None and pu and delivery and pu.index <= index < delivery.index:
                label = "pu"
            if label is None and dates:
                previous = dates[-1]
                if previous.key == key and (not delivery or not (previous.index < delivery.index <= index)):
                    label = previous.role
                elif previous.role == "pu":
                    label = "del"
            if label is None:
                label = "pu"
            # Distinct dates on a shared line denote two appointments.
            if dates and dates[-1].index == index and dates[-1].key != key:
                label = "del" if dates[-1].role == "pu" else dates[-1].role
            dates.append(_DateEvent(index, match.start(), match.end(), day, label, key))

    days: dict[str, dict[object, str]] = {"pu": {}, "del": {}}
    times: dict[str, list[str]] = {"pu": [], "del": []}
    for event in dates:
        days[event.role].setdefault(event.key, event.day)

    previous_role: str | None = None
    for index, line in enumerate(lines):
        line_dates = [event for event in dates if event.index == index]
        line_times = _time_tokens(line)
        role = _role(line)
        if role is None and previous_role and not (delivery and index == delivery.index):
            role = previous_role
        elif role is None and delivery and index >= delivery.index:
            role = "del"
        elif role is None and pu and index >= pu.index:
            role = "pu"
        if line_dates:
            role = line_dates[-1].role
        if role:
            previous_role = role
        if not line_times and role:
            note = re.search(r"\b(?:ready\s+now|FCFS|by\s+appointment|appointment(?:\s+only)?|anytime|TBD)\b", line, re.I)
            if note:
                value = " ".join(note.group().split())
                line_times = [(note.start(), value.upper() if value.lower() in {"fcfs", "tbd"} else value.capitalize())]
        if not line_dates and role:
            for match in WEEKDAY.finditer(line):
                day = next(name for name in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
                           if name.lower().startswith(match.group()[:3].lower()))
                if day not in days[role].values():
                    days[role][day] = day
        for pos, value in line_times:
            assigned = role
            if line_dates:
                prior = [event for event in line_dates if event.start < pos]
                assigned = prior[-1].role if prior else line_dates[0].role
            if assigned and value not in times[assigned] and len(times[assigned]) < 2:
                times[assigned].append(value)

    # A repeated date in the same stop is benign. A same-day date after the
    # delivery stop is a distinct event and remains the delivery day.
    return (_unique(set(days["pu"].values())), " to ".join(times["pu"]),
            _unique(set(days["del"].values())), " to ".join(times["del"]))


def _clean_lines(raw: str) -> list[str]:
    text = raw.replace("\u2192", " ").replace("\u2190", " ").replace("\u2013", "-")
    text = PHONE.sub(" ", text.replace("\u00a0", " "))
    return [line.strip() for line in text.splitlines() if line.strip()]


def _panel_lines(layout: dict[str, list[str]] | None, name: str) -> list[str]:
    values = layout.get(name) if isinstance(layout, dict) else None
    return _clean_lines("\n".join(values)) if isinstance(values, list) and all(isinstance(v, str) for v in values) else []


def _comment_lines(lines: list[str]) -> list[str]:
    result: list[str] = []
    inside = False
    for line in lines:
        if re.fullmatch(r"comments?\s*:?", line, re.I):
            inside = True
        elif inside:
            if MARKET.search(line) or re.fullmatch(r"(?:contact information|equipment|load resources)", line, re.I):
                inside = False
            else:
                result.append(line)
    return result


def _schedule_role(line: str, pos: int, fallback: str | None) -> str | None:
    labels = sorted([(match.start(), match.end(), "pu") for match in PU_LABEL.finditer(line)]
                    + [(match.start(), match.end(), "del") for match in DEL_LABEL.finditer(line)])
    preceding = [label for label in labels if label[0] < pos]
    if not preceding:
        return fallback
    if len(preceding) > 1:
        previous, last = preceding[-2:]
        if previous[2] != last[2] and re.fullmatch(r"\s*(?:and|/|&|or)\s*", line[previous[1]:last[0]], re.I):
            return None
    return preceding[-1][2]


def _calculator_appointments(route: list[str], pu: _Place | None, delivery: _Place | None,
                             comments: list[str], today: _dt.date | None) -> tuple[str, str, str, str]:
    """Bind schedules to stops or explicit comment roles, retaining posted dates."""
    days: dict[str, dict[tuple[int, int, int | None] | str, str]] = {"pu": {}, "del": {}}
    times: dict[str, set[str]] = {"pu": set(), "del": set()}
    cutoffs: set[str] = set()
    cutoff_pattern = re.compile(r"\b(?:shipping|shipper|pick\s*-?\s*up)\s+(?:is\s+)?(?:open\s+)?until\s+([^,;|]+)", re.I)
    ready_pattern = re.compile(r"\bready\s+now\b", re.I)
    for source, spatial in ((route, True), (comments, False)):
        previous_role: str | None = None
        for index, line in enumerate(source):
            stop_role = ("del" if delivery and index >= delivery.index else
                         "pu" if pu and index >= pu.index else None) if spatial else None
            if spatial and ((pu and index == pu.index) or (delivery and index == delivery.index)):
                previous_role = stop_role
            if not spatial and not (PU_LABEL.search(line) or DEL_LABEL.search(line)
                                    or ready_pattern.search(line) or cutoff_pattern.search(line)):
                remainder = RELATIVE_DAY.sub(" ", WEEKDAY.sub(" ", TIME.sub(" ", SHORT_TIME_RANGE.sub(" ", SHORT_MILITARY_RANGE.sub(" ", DATE.sub(" ", line))))))
                remainder = re.sub(r"\b(?:no\s+(?:later|earlier)\s+than|not\s+(?:before|after)|"
                                   r"after|by|before|until|at|from|to|FCFS|appointment|only|anytime|TBD)\b", " ", remainder, flags=re.I)
                if re.search(r"[A-Za-z0-9]", remainder):
                    previous_role = None
            fallback = previous_role or stop_role
            if PU_LABEL.search(line) or DEL_LABEL.search(line):
                previous_role = _role(line)
            line_dates = list(DATE.finditer(line))
            for match in line_dates:
                role = _schedule_role(line, match.start(), fallback)
                date = _calendar_date(match.group(), today)
                if role and date:
                    display = f"{date:%b} {date.day}" if re.match(r"[A-Za-z]", match.group()) else match.group()
                    # A repeated month/day and ISO representation is one appointment.
                    key = (date.month, date.day, date.year)
                    days[role][key] = days[role].get(key, display)
            if not line_dates:
                for match in RELATIVE_DAY.finditer(line):
                    role = _schedule_role(line, match.start(), fallback)
                    if role:
                        date = (today or _dt.date.today()) + _dt.timedelta(days=match.group().casefold() == "tomorrow")
                        days[role][(date.month, date.day, date.year)] = match.group().capitalize()
                for match in WEEKDAY.finditer(line):
                    role = _schedule_role(line, match.start(), fallback)
                    if role:
                        day = next(name for name in ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
                                   if name.lower().startswith(match.group()[:3].lower()))
                        days[role][day] = day
            cutoff_spans = []
            for match in cutoff_pattern.finditer(line):
                if _schedule_role(line, match.start(), None) == "del":
                    continue
                tokens = _time_tokens(match[1])
                if len(tokens) == 1:
                    cutoffs.add(tokens[0][1])
                    cutoff_spans.append(match.span())
            for match in ready_pattern.finditer(line):
                if _schedule_role(line, match.start(), fallback) != "del":
                    times["pu"].add("Ready now")
            grouped: dict[str, list[str]] = {"pu": [], "del": []}
            for pos, value in _time_tokens(line):
                if any(start <= pos < end for start, end in cutoff_spans):
                    continue
                role = _schedule_role(line, pos, fallback)
                if role and value not in grouped[role]:
                    grouped[role].append(value)
            if not _time_tokens(line):
                note = re.search(r"\b(?:FCFS|by\s+appointment|appointment(?:\s+only)?|anytime|TBD)\b", line, re.I)
                if note:
                    role = _schedule_role(line, note.start(), fallback)
                    if role:
                        value = " ".join(note.group().split())
                        grouped[role].append(value.upper() if value.lower() in {"fcfs", "tbd"} else value.capitalize())
            for role, values in grouped.items():
                if values:
                    times[role].add(" to ".join(values))
    # A weekday alongside its explicit date repeats the same information.
    for role in days:
        date_keys = [key for key in days[role] if isinstance(key, tuple)]
        if len(date_keys) == 1:
            month, day, year = date_keys[0]
            weekday = _dt.date(year, month, day).strftime("%A")
            days[role].pop(weekday, None)
    pickup_time = _unique(times["pu"])
    if pickup_time == "Ready now" and cutoffs:
        pickup_time = f"Ready now until {_unique(cutoffs)}" if len(cutoffs) == 1 else ""
    return (_unique(set(days["pu"].values())), pickup_time,
            _unique(set(days["del"].values())), _unique(times["del"]))


def parse_dat_text(raw: str, *, today: _dt.date | None = None,
                   layout: dict[str, list[str]] | None = None) -> dict[str, str]:
    """Return the extracted text fields. Empty means review is required.

    ``today`` makes year inference testable. Optional OCR ``layout`` supplies
    trip, equipment, and calculator panel lines in visual order.
    """
    fields = {field: "" for field in FIELDS}
    lines = _clean_lines(raw)
    headings = [index for index, line in enumerate(lines) if RATE_CALCULATION.fullmatch(line)]
    trip_panel = _panel_lines(layout, "trip")
    equipment_panel = _panel_lines(layout, "equipment")
    calculator_panel = _panel_lines(layout, "calculator")
    new_calculator = any(re.fullmatch(r"rate\s+calculator\s*:?", line, re.I) for line in lines + calculator_panel)
    if calculator_panel and not any(re.fullmatch(r"rate\s+per\s+mile\s+calculation\s*:?", line, re.I) for line in lines + calculator_panel):
        new_calculator = True
    trip = None
    if len(headings) == 1 or calculator_panel:
        end = headings[0] if len(headings) == 1 else len(lines)
        detail_end = next((i for i in range(end, len(lines)) if MARKET.search(lines[i])), len(lines))
        raw_calculation = lines[end + 1:detail_end]
        calculation = calculator_panel or raw_calculation
        calculation = calculation[:next((i for i, line in enumerate(calculation) if MARKET.search(line)), len(calculation))]
        trip = _expanded_trip(trip_panel, len(trip_panel), panel=True) if trip_panel else _expanded_trip(lines, end)
        if trip:
            start, route, pu, delivery = trip
            route_deadhead = _deadhead(route, [pu, delivery], pu, allow_unlabeled=False)
            route_summary = route
            if trip_panel:
                raw_trip = _expanded_trip(lines, end)
                if raw_trip and (raw_trip[2].value, raw_trip[3].value) == (pu.value, delivery.value):
                    raw_start, raw_route = raw_trip[:2]
                    route_summary = lines[max(0, raw_start - 2):raw_start - 1] + raw_route + route
            else:
                route_summary = lines[max(0, start - 2):start - 1] + route
        else:
            # A clipped route should not hide a readable rate panel or import
            # cities and search radii from the rest of the DAT page.
            route, route_summary, route_deadhead = [], [], ""
            pu = delivery = None
        details = equipment_panel or (route + raw_calculation)
        fields["deadhead"], fields["miles"], fields["rate"] = _expanded_metrics(
            calculation, route_summary, route_deadhead, spatial=bool(calculator_panel))
        if calculator_panel:
            pay = _calculator_pay(calculation, allow_bare=True) | _calculator_pay(raw_calculation)
            if pay:
                fields["rate"] = _unique(pay)
    else:
        details = route = _posting_scope(lines)
        places = _places(route)
        pu, delivery = _route(places)
        fields["deadhead"] = _deadhead(route, places, pu)
        fields["miles"] = _miles(route)
        fields["rate"] = _rate(route)
    if pu:
        fields["pu_location"] = pu.value
    if delivery:
        fields["del_location"] = delivery.value
    weight = _unique({_integer(match.group(1)) for line in details for match in WEIGHT.finditer(line)})
    if weight:
        fields["weight"] = f"{int(weight):,}"
    fields["commodity"] = _commodity(details)
    fields["reference_id"] = _reference_id(details)
    appointments = (_calculator_appointments(route, pu, delivery, _comment_lines(lines), today)
                    if new_calculator else _appointments(route, pu, delivery, today))
    fields["pu_day"], fields["pu_time"], fields["del_day"], fields["del_time"] = appointments
    if trip and not trip_panel and not fields["pu_day"] and len(calculation) >= 3 and calculation[0].casefold() == "trip":
        # In split-column OCR the pickup date can appear before a repeated delivery city.
        repeated_delivery = _places(calculation[2:3])
        if DATE.fullmatch(calculation[1]) and len(repeated_delivery) == 1 and repeated_delivery[0].value == delivery.value:
            fields["pu_day"] = calculation[1] if new_calculator else date_string_to_weekday(calculation[1], today=today)
    return fields


_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_TRUCK_TYPE = re.compile(
    r"\b(Dry\s+Van|Van|Reefer|Refrigerated|Flatbed|Step\s*Deck|Power\s*Only|"
    r"Box\s*Truck|Sprinter|Hotshot|Conestoga|Lowboy|RGN|Tanker|Hopper)\b",
    re.I,
)
_LOAD_SIZE = re.compile(r"\b(Full|Partial)\b", re.I)
_TRAILER_LEN = re.compile(r"\b(\d{2}(?:\.\d+)?)\s*(?:ft\.?|feet|')\b", re.I)
_ALERT_PATTERNS = (
    ("Hazmat", re.compile(r"\bhazmat\b|\bhazardous\s+material", re.I)),
    ("Team", re.compile(r"\bteam\s+(?:required|driver|load|only|needed)\b|\b(?:must\s+be|need)\s+(?:a\s+)?team\b", re.I)),
    ("Driver Assist", re.compile(r"\bdriver\s+assist\b|\btailgate\b", re.I)),
    ("TWIC", re.compile(r"\btwic\b", re.I)),
    ("Tarps", re.compile(r"\btarps?\b", re.I)),
    ("Lumper", re.compile(r"\blumpers?\b", re.I)),
    ("Blind", re.compile(r"\bblind\s+(?:shipment|bill|bol|load)\b", re.I)),
    ("Multi-Stop", re.compile(r"\b(?:multi[\s-]?stop|extra\s+stops?|\d+\s+stops?)\b", re.I)),
    ("Temp Controlled", re.compile(r"\b(?:reefer|temp(?:erature)?\s*control(?:led)?|continuous\s+temp|frozen|chilled)\b", re.I)),
    ("Drop & Hook", re.compile(r"\bdrop\s*(?:&|and|/)\s*hook\b", re.I)),
    ("No Touch", re.compile(r"\bno[\s-]?touch\b", re.I)),
    ("Strict Appt", re.compile(r"\b(?:strict\s+appt|strict\s+appointment|must\s+make\s+appt)\b", re.I)),
)


def parse_dat_insights(raw: str, *, layout: dict[str, list[str]] | None = None) -> dict[str, object]:
    """Extract non-offer context: equipment summary, contacts, comments, and dispatch alerts."""
    phones: list[str] = []
    for match in PHONE.finditer(raw):
        cleaned = " ".join(match.group(0).split())
        if cleaned not in phones:
            phones.append(cleaned)
        if len(phones) >= 3:
            break

    emails: list[str] = []
    for match in _EMAIL.finditer(raw):
        address = match.group(0)
        lowered = address.casefold()
        if lowered.endswith("@dat.com") or ".dat.com" in lowered:
            continue
        if address not in emails:
            emails.append(address)
        if len(emails) >= 3:
            break

    lines = _clean_lines(raw)
    comment_list = _comment_lines(lines)
    comments = "\n".join(comment_list)

    equipment_panel = _panel_lines(layout, "equipment")
    trip_panel = _panel_lines(layout, "trip")
    if equipment_panel:
        equip_source = equipment_panel
    else:
        scoped = _posting_scope(lines)
        equip_source = scoped or [
            line for line in lines[:next((i for i, l in enumerate(lines) if MARKET.search(l)), len(lines))]
            if not re.match(r"^(?:search|filter)\b", line, re.I)
        ]

    load_size = ""
    trailer_len = ""
    truck_type = ""
    for line in equip_source:
        if CITY.search(line) or MARKET.search(line):
            continue
        if not load_size and (m := _LOAD_SIZE.search(line)):
            load_size = m.group(1).capitalize()
        if not trailer_len and (m := _TRAILER_LEN.search(line)):
            trailer_len = f"{m.group(1)} ft"
        if not truck_type and (m := _TRUCK_TYPE.search(line)):
            token = " ".join(m.group(1).split())
            truck_type = token.upper() if token.casefold() == "rgn" else token.title()
    equipment = " · ".join(part for part in (load_size, trailer_len, truck_type) if part)

    alert_lines = comment_list + equipment_panel + trip_panel
    if not alert_lines:
        alert_lines = _posting_scope(lines) or lines[:next((i for i, l in enumerate(lines) if MARKET.search(l)), len(lines))]
    alert_text = "\n".join(alert_lines)
    alerts = [label for label, pattern in _ALERT_PATTERNS if pattern.search(alert_text)]

    return {
        "equipment": equipment,
        "phones": phones,
        "emails": emails,
        "comments": comments,
        "alerts": alerts,
    }
