"""Validated load fields, offer formatting, and image crop boundaries."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import math
import re
from typing import Mapping, Sequence


FIELD_LABELS = {
    "pu_location": "PU city & state",
    "pu_day": "PU day",
    "pu_time": "PU time",
    "del_location": "DEL city & state",
    "del_day": "DEL day",
    "del_time": "DEL time",
    "weight": "Weight (lb)",
    "commodity": "Commodity",
    "deadhead": "Deadhead (mi)",
    "miles": "Loaded miles",
    "rate": "Rate ($)",
    "max_rate": "Max rate ($)",
}
FREE_TEXT_FIELDS = {"pu_day", "pu_time", "del_day", "del_time", "commodity"}

_NUMBER = re.compile(r"(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?\Z")
_LOCATION = re.compile(r"(?P<city>[^\d,\n]+),\s*(?P<state>[A-Za-z]{2})\Z")
_CLOCK = re.compile(
    r"(?:(?P<colon>\d{1,2}):(?P<minute>\d{2})\s*(?P<colon_ampm>AM|PM)?"
    r"|(?P<hour_ampm>\d{1,2})\s*(?P<ampm>AM|PM)"
    r"|(?P<military>[01]?\d|2[0-3])(?P<military_min>[0-5]\d))\Z",
    re.I,
)
_DAY_NAMES = {
    "today": "Today", "tomorrow": "Tomorrow",
    "mon": "Monday", "monday": "Monday",
    "tue": "Tuesday", "tues": "Tuesday", "tuesday": "Tuesday",
    "wed": "Wednesday", "wednesday": "Wednesday",
    "thu": "Thursday", "thur": "Thursday", "thurs": "Thursday", "thursday": "Thursday",
    "fri": "Friday", "friday": "Friday",
    "sat": "Saturday", "saturday": "Saturday",
    "sun": "Sunday", "sunday": "Sunday",
}
_NOTE = re.compile(r"(?:ready\s+now|FCFS\b.*|(?:by\s+)?appointment\b.*|open\b.*|anytime\b.*|TBD)\Z", re.I)
_MILITARY_RANGE = re.compile(r"(?P<h1>[01]\d|2[0-3])\s*(?:-|–|—|to)\s*(?P<h2>[01]\d|2[0-3])(?P<m2>[0-5]\d)\Z", re.I)


_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\ufeff]")
_SPACE_ALIASES_RE = re.compile(r"[\u00a0\u2007\u202f\t]+")
_WEIGHT_UNIT = r"lbs?\.?|pounds?\.?"
_MILE_UNIT = r"mi\.?|miles?\.?"
_MAX_COMPUTED_RATE = Decimal("1e15")


def sanitize_free_text(value: str) -> str:
    """Normalize web-copied spaces/tabs/zero-width chars while preserving newlines for validation."""
    text = _ZERO_WIDTH_RE.sub("", str(value))
    text = _SPACE_ALIASES_RE.sub(" ", text)
    return text.strip()


def _clock_value(value: str) -> str | None:
    value = re.sub(r"\b([ap])\.m\.", lambda match: match.group(1) + "M", value.strip(), flags=re.I)
    match = _CLOCK.fullmatch(value)
    if not match:
        return None
    if match.group("military") is not None:
        hour = int(match.group("military"))
        minute = int(match.group("military_min"))
    elif match.group("hour_ampm") is not None:
        hour = int(match.group("hour_ampm"))
        minute = 0
        if not 1 <= hour <= 12:
            return None
        if match.group("ampm").upper() == "PM":
            hour = hour % 12 + 12
        else:
            hour %= 12
    else:
        hour = int(match.group("colon"))
        minute = int(match.group("minute"))
        suffix = match.group("colon_ampm")
        if suffix:
            if not 1 <= hour <= 12:
                return None
            hour = hour % 12 + (12 if suffix.upper() == "PM" else 0)
        elif hour > 23:
            return None
    if minute > 59:
        return None
    return f"{hour % 12 or 12}{f':{minute:02d}' if minute else ''}{'AM' if hour < 12 else 'PM'}"


def _range_parts(value: str) -> tuple[str, ...] | None:
    """Return a single clock value or a two-part clock window."""
    value = value.strip()
    if not value:
        return None
    if _clock_value(value) is not None:
        return (value,)
    mil = _MILITARY_RANGE.fullmatch(value)
    if mil:
        return (f"{mil.group('h1')}00", f"{mil.group('h2')}{mil.group('m2')}")
    for divider in (r"\s+to\s+", r"\s*[-–—]\s*"):
        pieces = re.split(divider, value, maxsplit=1, flags=re.I)
        if len(pieces) == 2 and re.fullmatch(r"(?:1[0-2]|0?[1-9])(?::[0-5]\d)?", pieces[0]):
            suffix = re.search(r"([ap])\.?m\.?$", pieces[1], re.I)
            end_hour = re.match(r"(\d{1,2})", pieces[1])
            if suffix and end_hour:
                start_hour = int(pieces[0].split(':')[0]) % 12
                if start_hour <= int(end_hour[1]) % 12:
                    pieces[0] += suffix[1] + "M"
                elif _clock_value(pieces[1]) is not None:
                    return (value,)  # Keep the original wording across an ambiguous AM/PM boundary.
        if len(pieces) == 2 and all(_clock_value(piece) is not None for piece in pieces):
            return tuple(pieces)
    return None


def _time_parts(value: str) -> tuple[str, ...] | None:
    """Return recognized clock tokens; notes remain a single unchanged value."""
    value = value.strip()
    if not value:
        return ()
    if (single := _range_parts(value)) is not None:
        return single
    qualified = re.fullmatch(r"(after|before|by|until|at|from|no later than|no earlier than|fcfs)\s+(.+)", value, re.I)
    if qualified and (sub := _range_parts(qualified[2])):
        prefix = "FCFS" if qualified[1].lower() == "fcfs" else qualified[1].capitalize()
        formatted = " to ".join(_clock_value(part) or part for part in sub)
        return (f"{prefix} {formatted}",)
    ready_until = re.fullmatch(r"ready\s+now\s+until\s+(.+)", value, re.I)
    if ready_until and (cutoff := _clock_value(ready_until[1])):
        return (f"Ready now until {cutoff}",)
    if _NOTE.fullmatch(value) and not re.search(r"\d\s*:\s*\d|\b\d{3,4}\b", value):
        return (value,)
    return None


def clean_time_str(value: str) -> str:
    """Normalize clock values and ranges without changing appointment notes."""
    value = str(value).strip()
    parts = _time_parts(value)
    if parts is None or not parts:
        return value
    if len(parts) == 1:
        return _clock_value(parts[0]) or parts[0]
    return " to ".join(_clock_value(part) or part for part in parts)


def _number(value: str, unit: str = "", currency: bool = False) -> Decimal:
    value = value.strip()
    if unit:
        value = re.sub(rf"\s*(?:{unit})\s*$", "", value, flags=re.I).strip()
    if currency and value.startswith("$"):
        value = value[1:].strip()
    if not _NUMBER.fullmatch(value):
        raise ValueError("Enter a finite, nonnegative number without an exponent")
    try:
        number = Decimal(value.replace(",", ""))
    except InvalidOperation as exc:
        raise ValueError("Enter a valid number") from exc
    if not number.is_finite() or number < 0:
        raise ValueError("Enter a finite, nonnegative number")
    return number


def _field_error(key: str, value: str) -> str | None:
    if not value:
        return f"{FIELD_LABELS[key]} is missing"
    if key.endswith("_location"):
        from load_parser import STATES

        location = _LOCATION.fullmatch(value)
        if not location or not location.group("city").strip() or location.group("state").upper() not in STATES:
            return "Enter a city and supported state or province, such as Atlanta, GA"
    elif key in FREE_TEXT_FIELDS:
        cleaned = sanitize_free_text(value)
        if len(cleaned) > 240 or "\n" in cleaned or "\r" in cleaned or not cleaned.isprintable():
            return f"Enter {FIELD_LABELS[key].lower()} on one line"
    elif key in ("weight", "deadhead", "miles", "rate", "max_rate"):
        unit = {"weight": _WEIGHT_UNIT, "deadhead": _MILE_UNIT, "miles": _MILE_UNIT}.get(key, "")
        try:
            _number(value, unit, currency=key in ("rate", "max_rate"))
        except ValueError as exc:
            return str(exc)
    return None


def validate_fields(fields: Mapping[str, str]) -> dict[str, str]:
    """Return field-level errors, including absent and blank required fields."""
    errors = {}
    for key in FIELD_LABELS:
        raw = fields.get(key, "")
        value = str(raw).strip() if raw is not None else ""
        error = _field_error(key, value)
        if error:
            errors[key] = error
    return errors


def _format_number(value: str, unit: str = "", currency: bool = False) -> str:
    return format(_number(value, unit, currency), "f")


def _field(fields: Mapping[str, str], key: str) -> str:
    value = fields.get(key, "")
    return str(value).strip() if value is not None else ""


def total_miles(fields: Mapping[str, str]) -> Decimal | None:
    """Compute distance only when both components are supplied and valid."""
    deadhead, loaded = _field(fields, 'deadhead'), _field(fields, 'miles')
    if not deadhead or not loaded:
        return None
    return _number(deadhead, _MILE_UNIT) + _number(loaded, _MILE_UNIT)


def miles_value(value: str) -> Decimal:
    return _number(value, _MILE_UNIT)


def rate_value(value: str) -> Decimal:
    return _number(value, currency=True)


def format_offer(fields: Mapping[str, str], *, include_reference: bool = False) -> str:
    """Build the load offer with visible placeholders for blank fields."""
    errors = validate_fields(fields)
    invalid = {key: message for key, message in errors.items() if _field(fields, key)}
    if invalid:
        raise ValueError("; ".join(f"{FIELD_LABELS[key]}: {message}" for key, message in invalid.items()))

    def value(key: str) -> str:
        raw = _field(fields, key)
        if key in FREE_TEXT_FIELDS and raw:
            raw = sanitize_free_text(raw)
        return raw or "___"

    def day(key: str) -> str:
        text = sanitize_free_text(_field(fields, key))
        if not text:
            return "___"
        normalized = _DAY_NAMES.get(text.lower().rstrip(".,"))
        if normalized:
            return normalized
        from load_parser import date_string_to_weekday

        weekday = date_string_to_weekday(text)
        return f"{weekday}, {text}" if weekday else text

    def clock(key: str) -> str:
        text = sanitize_free_text(_field(fields, key))
        return clean_time_str(text) if text else "___"

    def numeric(key: str, unit: str = "") -> str:
        text = _field(fields, key)
        return _format_number(text, unit, currency=key in ("rate", "max_rate")) if text else "___"

    # Preserve the user's/grouped weight display, as in the original template.
    weight = re.sub(rf"\s*(?:{_WEIGHT_UNIT})\s*$", "", _field(fields, "weight"), flags=re.I).strip() or "___"
    total = total_miles(fields)
    total_text = format(total, 'f') if total is not None else '___'
    offer = (
        "Load Offer :\n"
        f"PU: {value('pu_location')}- {day('pu_day')}  @{clock('pu_time')}\n"
        f"DEL: {value('del_location')} - {day('del_day')} @{clock('del_time')}\n"
        f"Weight: {weight} lb\n"
        f"Commodity: {value('commodity')}\n"
        f"DH: {numeric('deadhead', _MILE_UNIT)} miles\n"
        f"Loaded Miles : {numeric('miles', _MILE_UNIT)}\n"
        f"Total Miles : {total_text}\n"
        f"Rate : ${numeric('rate')} - Max Rate is ${numeric('max_rate')}"
    )
    if include_reference:
        ref = sanitize_free_text(_field(fields, "reference_id"))
        if ref and len(ref) <= 160 and "\n" not in ref and "\r" not in ref and ref.isprintable():
            offer += f"\nReference ID: {ref}"
    return offer


def clamp_crop(box: Sequence[float], image_size: Sequence[int]) -> tuple[int, int, int, int] | None:
    """Intersect a selection with source-image pixels, or return None if empty."""
    if len(box) != 4 or len(image_size) != 2:
        return None
    try:
        x0, y0, x1, y1 = (float(part) for part in box)
        width, height = (int(part) for part in image_size)
    except (TypeError, ValueError, OverflowError):
        return None
    if not all(map(math.isfinite, (x0, y0, x1, y1))) or width <= 0 or height <= 0:
        return None
    if x0 == x1 or y0 == y1:
        return None
    left = min(width, max(0, math.floor(min(x0, x1))))
    top = min(height, max(0, math.floor(min(y0, y1))))
    right = min(width, max(0, math.ceil(max(x0, x1))))
    bottom = min(height, max(0, math.ceil(max(y0, y1))))
    return (left, top, right, bottom) if left < right and top < bottom else None


def parse_rpm_shortcut(text: str, total_mi: Decimal | None) -> str | None:
    """Convert an `@rate` per-mile shortcut (e.g. `@2.50`) into a whole-dollar total."""
    if total_mi is None or total_mi <= 0:
        return None
    match = re.fullmatch(r"@\s*\$?(\d+(?:\.\d+)?)", text.strip())
    if not match:
        return None
    try:
        rpm = Decimal(match.group(1))
        if not rpm.is_finite() or rpm <= 0:
            return None
        product = rpm * total_mi
        if not product.is_finite() or product > _MAX_COMPUTED_RATE:
            return None
        amount = int(product.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except (InvalidOperation, OverflowError, ValueError):
        return None
    return str(amount) if amount > 0 else None


def compute_bumped_max_rate(
    current_max_rate: str,
    base_rate: str,
    *,
    delta_amount: int = 0,
    percent: int = 0,
    total_mi: Decimal | None = None,
) -> tuple[str | None, str | None]:
    """Compute a cumulative Max rate bump starting from current Max rate (or Rate when empty)."""
    base: Decimal | None = None
    max_text = str(current_max_rate or "").strip()
    if max_text.startswith("@"):
        resolved = parse_rpm_shortcut(max_text, total_mi)
        if resolved is not None:
            base = Decimal(resolved)
    elif max_text:
        try:
            parsed = rate_value(max_text)
            if parsed > 0:
                base = parsed
        except ValueError:
            base = None

    if base is None:
        rate_text = str(base_rate or "").strip()
        if rate_text:
            try:
                parsed = rate_value(rate_text)
                if parsed > 0:
                    base = parsed
            except ValueError:
                base = None

    if base is None or not base.is_finite() or base <= 0:
        return None, None
    if base > _MAX_COMPUTED_RATE:
        return None, "Rate value is too large to adjust."

    try:
        if percent:
            target = base * (Decimal("100") + Decimal(percent)) / Decimal("100")
        else:
            target = base + Decimal(delta_amount)
        if not target.is_finite() or target <= 0:
            return None, "Max rate must stay above $0."
        if target > _MAX_COMPUTED_RATE:
            return None, "Rate value is too large to adjust."
        rounded = target.quantize(Decimal("1"), rounding=ROUND_HALF_UP)
        if rounded <= 0:
            return None, "Max rate must stay above $0."
        return str(int(rounded)), None
    except (InvalidOperation, OverflowError, ValueError):
        return None, "Rate value is too large to adjust."


def sanity_warnings(fields: Mapping[str, str]) -> list[str]:
    """Return non-blocking alerts for likely numeric entry mistakes."""
    warnings: list[str] = []

    def safe_num(key: str, unit: str = "", currency: bool = False) -> Decimal | None:
        raw = _field(fields, key)
        if not raw:
            return None
        try:
            return _number(raw, unit, currency=currency)
        except ValueError:
            return None

    rate = safe_num("rate", currency=True)
    max_rate = safe_num("max_rate", currency=True)
    weight = safe_num("weight", _WEIGHT_UNIT)
    try:
        total = total_miles(fields)
    except ValueError:
        total = None

    if rate is not None and max_rate is not None and max_rate < rate:
        warnings.append(f"Max rate (${max_rate:f}) is lower than Rate (${rate:f}). Check for a typo.")
    if weight is not None and weight > Decimal("45000"):
        warnings.append("Weight exceeds 45,000 lb — check legal dry-van limit.")
    if total is not None and total > 0:
        if rate is not None:
            rpm = rate / total
            if rpm < Decimal("0.50"):
                warnings.append(f"All-in rate (${rpm:.2f}/mi) looks unusually low — check rate or miles.")
            elif rpm > Decimal("15.00"):
                warnings.append(f"All-in rate (${rpm:.2f}/mi) looks unusually high — check rate or miles.")
        if max_rate is not None and (max_rate / total) > Decimal("20.00"):
            warnings.append(f"Max rate (${max_rate / total:.2f}/mi) looks unusually high — check max rate or miles.")
    return warnings
