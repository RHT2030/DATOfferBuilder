"""Match parsed values to measured OCR words; absent matches stay unavailable.

All rectangles use ``(left, top, right, bottom)`` in the worker's input image.
The caller translates them when that input was a crop of a larger screenshot.
"""
from __future__ import annotations

import datetime
import math
import re
from statistics import median

from load_parser import (CITY, DATE, RELATIVE_DAY, SHORT_MILITARY_RANGE, SHORT_TIME_RANGE, TIME, TIME_QUALIFIER,
                         WEEKDAY, _comment_lines, _schedule_role, _time_tokens, date_string_to_weekday)


def _normal(value):
    return "".join(character for character in str(value).casefold() if character.isalnum())


def _normal_location(value):
    text = CITY.sub(lambda match: f"{match[1]}, {match[2].replace('0', 'O')}", str(value))
    return _normal(text)


def _words(value, image_size):
    """Reject malformed geometry instead of inventing a source rectangle."""
    if not isinstance(value, list):
        return []
    result = []
    for word in value:
        if not isinstance(word, dict) or not isinstance(word.get("text"), str):
            continue
        try:
            rect = tuple(float(n) for n in word["rect"])
            if len(rect) != 4 or not all(math.isfinite(n) for n in rect):
                continue
            left, top, right, bottom = rect
            if not (0 <= left < right <= image_size[0] and 0 <= top < bottom <= image_size[1]):
                continue
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if word["text"].strip():
            result.append({"text": word["text"].strip(), "rect": rect, "line": word.get("line")})
    return result


def _rows(words, *, fragments=True):
    rows = []
    stats = []
    for word in sorted(words, key=lambda w: ((w["rect"][1] + w["rect"][3]) / 2, w["rect"][0])):
        rect = word["rect"]
        word_height = rect[3] - rect[1]
        center = (rect[1] + rect[3]) / 2
        best_idx = -1
        best_dist = float("inf")
        for idx, (y, height) in enumerate(stats):
            dist = abs(y - center)
            if dist <= min(height, word_height) / 2 and dist < best_dist:
                best_dist = dist
                best_idx = idx
        if best_idx >= 0:
            row = rows[best_idx]
            row.append(word)
            stats[best_idx][0] = median((w["rect"][1] + w["rect"][3]) / 2 for w in row)
            stats[best_idx][1] = median(w["rect"][3] - w["rect"][1] for w in row)
        else:
            rows.append([word])
            stats.append([center, word_height])
    result = []
    for row in rows:
        row.sort(key=lambda w: w["rect"][0])
        if not fragments:
            result.append(row)
            continue
        limit = median(w["rect"][3] - w["rect"][1] for w in row) * 3
        pieces = [[]]
        for word in row:
            if pieces[-1] and word["rect"][0] - pieces[-1][-1]["rect"][2] > limit:
                pieces.append([])
            pieces[-1].append(word)
        result.extend(pieces)
    return result


def _text(row):
    return " ".join(word["text"] for word in row)


def _bounds(row):
    return (min(w["rect"][0] for w in row), min(w["rect"][1] for w in row),
            max(w["rect"][2] for w in row), max(w["rect"][3] for w in row))


def _span(row, start, end):
    selected, pos = [], 0
    for word in row:
        if pos < end and pos + len(word["text"]) > start:
            selected.append(word)
        pos += len(word["text"]) + 1
    return selected


def _matches(row, value, *, normal=_normal):
    wanted = normal(value)
    if not wanted:
        return []
    found = []
    for start in range(len(row)):
        for end in range(start + 1, min(len(row), start + 14) + 1):
            actual = normal(_text(row[start:end]))
            if actual == wanted:
                found.append(row[start:end])
                break
            if len(actual) > len(wanted):
                break
    return found


def _rects(groups):
    result = []
    for row in groups:
        for word in row:
            rect = tuple(word["rect"])
            if rect not in result:
                result.append(rect)
    return result


def _time_evidence(row):
    text = _text(row)
    result = []
    for start, value in _time_tokens(text):
        match = SHORT_MILITARY_RANGE.match(text, start) or SHORT_TIME_RANGE.match(text, start) or TIME.match(text, start)
        if match:
            qualifier = TIME_QUALIFIER.search(text[:start])
            begin = qualifier.start() if qualifier else start
            result.append((start, value, _span(row, begin, match.end())))
    return result


def _comments(words):
    by_line = {}
    for word in words:
        if isinstance(word.get("line"), int):
            by_line.setdefault(word["line"], []).append(word)
    ordered = [by_line[index] for index in sorted(by_line)]
    accepted = set(_comment_lines([_text(row) for row in ordered]))
    return [row for row in ordered if _text(row) in accepted]


_LABELS = {
    "weight": r"\bweight\b",
    "commodity": r"\bcommodity\b",
    "reference_id": r"\breference\s*(?:id|number|#)\b|\bref\s*(?:id|#)\b",
    "miles": r"\bloaded\s*(?:miles?|mi)\b|\btrip(?:\s+miles?)?\b",
    "deadhead": r"\bdead\s*head\b|\bDH\s*-?\s*[O0]\b",
    "rate": r"\bposted\s+rate\b|\btotal\s+pay\b|^rate\s*[:=]",
}
_COMPILED_LABELS = {field: re.compile(pattern, re.I) for field, pattern in _LABELS.items()}


def _extract_row_labels(rows):
    extracted = []
    for other in rows:
        text = _text(other)
        for field, pattern in _COMPILED_LABELS.items():
            label = pattern.search(text)
            if not label:
                continue
            label_words = _span(other, *label.span())
            if label_words:
                extracted.append((field, _bounds(label_words)))
    return extracted


def _label_score(key, row, match, row_labels):
    """Prefer the value's own row or aligned column label over repeated numbers."""
    value_bounds = _bounds(match)
    height = max(1, value_bounds[3] - value_bounds[1])
    candidates = []
    for field, bounds in row_labels:
        same_row = abs((bounds[1] + bounds[3] - value_bounds[1] - value_bounds[3]) / 2) <= height
        # A table label may be to the left of its value. A column label
        # above a value must align with it, so neighboring columns cannot win.
        distance = None
        if same_row and bounds[2] <= value_bounds[0] + height:
            distance = max(0, value_bounds[0] - bounds[2]) / height
        elif 0 <= value_bounds[1] - bounds[3] <= height * 4 and abs(bounds[0] - value_bounds[0]) <= height * 3:
            distance = 10 + (value_bounds[1] - bounds[3]) / height
        if distance is not None:
            candidates.append((distance, field))
    if candidates:
        nearest = min(candidates)[0]
        fields = {field for distance, field in candidates if abs(distance - nearest) < .1}
        if fields == {key}:
            return 4
        if key not in fields:
            return 0
    text = _text(row)
    if key == "weight" and re.search(r"\b(?:lbs?|pounds?)\b", text, re.I):
        return 2
    if key == "rate" and re.search(r"[$S]\s*\d", _text(match), re.I) and not re.search(r"/\s*m[il]|per\s+mile", text, re.I):
        return 2
    if key == "miles" and re.search(r"\bmi(?:les?)?\b", text, re.I) and not re.search(r"total|dead\s*head|DH|/", text, re.I):
        return 2
    return 0


def find_field_evidence(fields, source_evidence, *, today: datetime.date | None = None):
    """Return ``{field: [rect, ...]}`` for values supported by actual OCR words.

    No entry means no trustworthy source. This also covers typed/pasted text,
    calculated values without their own source, and values edited after OCR.
    ``today`` follows the parser's year inference when matching a weekday.
    """
    if not isinstance(fields, dict) or not isinstance(source_evidence, dict):
        return {}
    try:
        image_size = tuple(float(n) for n in source_evidence["image_size"])
        if len(image_size) != 2 or not all(math.isfinite(n) and n > 0 for n in image_size):
            return {}
    except (KeyError, TypeError, ValueError, OverflowError):
        return {}
    all_words = _words(source_evidence.get("words"), image_size)
    panels = source_evidence.get("panels", {})
    scoped = {}
    if isinstance(panels, dict):
        for name, words in panels.items():
            measured = _words(words, image_size)
            if measured:
                scoped[name] = _rows(measured)
    rows = _rows(all_words)
    trip_rows = scoped.get("trip", rows)
    result = {}

    # Locations also anchor schedule roles. Multiple copies of a location on
    # the same screenshot do not broaden the schedule beyond the Trip panel.
    stop_rows = {}
    for role in ("pu", "del"):
        key = role + "_location"
        matches = [(index, match) for index, row in enumerate(trip_rows)
                   for match in _matches(row, fields.get(key, ""), normal=_normal_location)]
        if matches and ("trip" in scoped or len(matches) == 1):
            result[key] = _rects([match for _, match in matches])
            stop_rows[role] = min(index for index, _ in matches)

    def role_for(index, text):
        pickup = bool(re.search(r"\b(?:pick\s*-?\s*up|origin|pu)\b", text, re.I))
        delivery = bool(re.search(r"\b(?:deliver(?:y)?|destination|drop\s*off|del)\b", text, re.I))
        if pickup != delivery:
            return "pu" if pickup else "del"
        if "trip" not in scoped:
            return None
        if "del" in stop_rows and index >= stop_rows["del"]:
            return "del"
        if "pu" in stop_rows and index >= stop_rows["pu"]:
            return "pu"
        return None

    schedule_rows = [(index, row, True) for index, row in enumerate(trip_rows)]
    if "trip" in scoped:
        schedule_rows.extend((0, row, False) for row in _comments(all_words))
    for role in ("pu", "del"):
        day_groups, time_groups, ready_groups, cutoff_groups = [], [], [], []
        wanted_day = fields.get(role + "_day", "")
        wanted_time = fields.get(role + "_time", "")
        for index, row, spatial in schedule_rows:
            text = _text(row)
            fallback = role_for(index, text) if spatial else None
            for date in DATE.finditer(text):
                if _schedule_role(text, date.start(), fallback) == role and wanted_day and (_normal(date.group()) == _normal(wanted_day)
                                   or date_string_to_weekday(date.group(), today=today) == wanted_day):
                    day_groups.append(_span(row, *date.span()))
            for weekday in list(WEEKDAY.finditer(text)) + list(RELATIVE_DAY.finditer(text)):
                if (_schedule_role(text, weekday.start(), fallback) == role and wanted_day
                        and _normal(wanted_day).startswith(_normal(weekday.group()))):
                    day_groups.append(_span(row, *weekday.span()))
            times = [(value, measured) for start, value, measured in _time_evidence(row)
                     if _schedule_role(text, start, fallback) == role]
            if wanted_time and " to ".join(value for value, _ in times) == wanted_time:
                time_groups.extend(measured for _, measured in times)
            note = re.search(r"\b(?:ready\s+now|FCFS|by\s+appointment|appointment(?:\s+only)?|anytime|TBD)\b", text, re.I)
            if note and _schedule_role(text, note.start(), fallback or ("pu" if re.match(r"ready", note.group(), re.I) else None)) == role:
                if _normal(note.group()) == _normal(wanted_time):
                    time_groups.append(_span(row, *note.span()))
                if re.fullmatch(r"ready\s+now", note.group(), re.I):
                    ready_groups.append(_span(row, *note.span()))
            if role == "pu" and wanted_time.startswith("Ready now until "):
                cutoff = re.search(r"\b(?:shipping|shipper|pick\s*-?\s*up)\s+(?:is\s+)?(?:open\s+)?until\s+([^,;|]+)", text, re.I)
                if cutoff and _schedule_role(text, cutoff.start(), None) != "del":
                    tokens = _time_tokens(cutoff[1])
                    if len(tokens) == 1 and tokens[0][1] == wanted_time[len("Ready now until "):]:
                        cutoff_groups.append(_span(row, *cutoff.span()))
        if day_groups:
            if "trip" in scoped or len(day_groups) == 1:
                result[role + "_day"] = _rects(day_groups)
        if wanted_time.startswith("Ready now until "):
            time_groups = ready_groups + cutoff_groups if ready_groups and cutoff_groups else []
        if time_groups:
            if "trip" in scoped or len(time_groups) == 1:
                result[role + "_time"] = _rects(time_groups)

    panel_cache = {}
    for key in ("weight", "commodity", "reference_id", "miles", "deadhead", "rate"):
        value = fields.get(key, "")
        if not value:
            continue
        panel = "equipment" if key in {"weight", "commodity", "reference_id"} else "calculator"
        if panel not in panel_cache:
            candidates = scoped.get(panel, rows)
            # Full physical rows provide labels at the left of a table value;
            # fragments preserve separate aligned column labels above values.
            label_rows = candidates + _rows([w for row in candidates for w in row], fragments=False)
            panel_cache[panel] = (candidates, _extract_row_labels(label_rows))
        candidates, row_labels = panel_cache[panel]
        matches = []
        for row in candidates:
            for match in _matches(row, value):
                score = _label_score(key, row, match, row_labels)
                if key == "commodity" and panel in scoped:
                    score = max(score, 2)
                if score:
                    matches.append((score, match))
        if key == "deadhead" and "pu" in stop_rows:
            row = trip_rows[stop_rows["pu"]]
            for match in _matches(row, value):
                if re.search(r"\(\s*" + re.escape(str(value)) + r"\s*\)", _text(row)):
                    matches.append((2, match))
        if matches and (panel in scoped or len(matches) == 1):
            best = max(score for score, _ in matches)
            result[key] = _rects([match for score, match in matches if score == best])
    return result
