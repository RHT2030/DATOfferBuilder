"""Isolated, local Windows OCR process for one image file."""

from __future__ import annotations

from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import re
from statistics import median
import sys
import tempfile
import time
from typing import Iterable

from PIL import Image, ImageOps, ImageStat

from load_parser import DATE, _date_parts, date_string_to_weekday


ENGINE_NAME = "Windows built-in OCR"
_MAX_SIDE = 3800
_OCR_SECONDS = 28.0
_MAX_IMAGE_PIXELS = 80_000_000
_MAX_IMAGE_FILE_BYTES = 50 * 1024 * 1024
Image.MAX_IMAGE_PIXELS = _MAX_IMAGE_PIXELS


@dataclass(frozen=True)
class _Word:
    text: str
    x: float
    y: float
    width: float
    height: float

    @property
    def right(self) -> float:
        return self.x + self.width

    @property
    def middle_y(self) -> float:
        return self.y + self.height / 2


def _join_words(words: Iterable[_Word]) -> str:
    text = " ".join(word.text for word in words)
    text = re.sub(r"\s+([,;:)])", r"\1", text)
    text = re.sub(r"\(\s+", "(", text)
    text = re.sub(r"(?<=\d)\s*:\s*(?=\d)", ":", text)
    text = re.sub(r"(?<=\d)\s*([-–—])\s*(?=\d)", r"\1", text)
    return text.strip()


def _word_rows(words: Iterable[_Word]) -> list[list[_Word]]:
    """Reunite words split into separate OCR lines using their vertical overlap."""
    rows: list[list[_Word]] = []
    stats: list[list[float]] = []
    for word in sorted(words, key=lambda value: (value.middle_y, value.x)):
        best_idx = -1
        best_dist = float("inf")
        for idx, (center, height) in enumerate(stats):
            dist = abs(word.middle_y - center)
            if dist <= min(word.height, height) / 2 and dist < best_dist:
                best_dist = dist
                best_idx = idx
        if best_idx >= 0:
            row = rows[best_idx]
            row.append(word)
            stats[best_idx][0] = median(value.middle_y for value in row)
            stats[best_idx][1] = median(value.height for value in row)
        else:
            rows.append([word])
            stats.append([word.middle_y, word.height])
    return sorted(
        (sorted(row, key=lambda value: value.x) for row in rows),
        key=lambda row: median(word.middle_y for word in row),
    )


def _row_fragments(row: list[_Word]) -> list[list[_Word]]:
    """Keep nearby words together without joining text across a column gutter."""
    if not row:
        return []
    gap_limit = median(word.height for word in row) * 3
    fragments = [[row[0]]]
    for word in row[1:]:
        if word.x - fragments[-1][-1].right > gap_limit:
            fragments.append([])
        fragments[-1].append(word)
    return fragments


def _recover_panels(lines: Iterable[object]) -> dict[str, list[list[_Word]]]:
    """Recover anchored DAT panels without changing the original OCR transcript.

    Coordinates are relative to the headings, rather than the image edges, so
    a full-page capture and a cropped detail panel use the same rules. Older
    results without complete word geometry deliberately fall back to their
    raw text. Both calculator headings use the same measured panel anchors.
    """
    lines = list(lines)
    tokens = set(re.findall(r"[a-z]+", " ".join(str(getattr(line, "text", "")).casefold() for line in lines)))
    if not {"trip", "equipment", "rate"}.issubset(tokens) or not (
        "calculator" in tokens or {"per", "mile", "calculation"}.issubset(tokens)
    ):
        return {}
    source_lines: list[list[_Word]] = []
    for line in lines:
        if not str(getattr(line, "text", "")).strip():
            continue
        source_words = getattr(line, "words", None)
        if source_words is None:
            return {}
        words = []
        for word in source_words:
            text = str(getattr(word, "text", "")).strip()
            if not text:
                continue
            try:
                rect = word.bounding_rect
                bounds = tuple(float(getattr(rect, name)) for name in ("x", "y", "width", "height"))
            except (AttributeError, TypeError, ValueError, OverflowError):
                return {}
            if not all(math.isfinite(value) for value in bounds) or min(bounds[:2]) < 0 or min(bounds[2:]) <= 0:
                return {}
            words.append(_Word(text, *bounds))
        if not words:
            return {}
        source_lines.append(words)

    rows = _word_rows(word for line in source_lines for word in line)
    headings: dict[str, list[list[_Word]]] = {}
    for row in rows:
        for fragment in _row_fragments(row):
            name = re.sub(r"[^a-z0-9]+", " ", _join_words(fragment).casefold()).strip()
            if name in {"trip", "equipment", "rate calculator", "rate per mile calculation", "contact information", "comments", "company", "company information"} or name.startswith("market rates"):
                headings.setdefault("market rates" if name.startswith("market rates") else name, []).append(fragment)

    candidates = []
    for trip in headings.get("trip", []):
        for equipment in headings.get("equipment", []):
            for calculator in headings.get("rate calculator", []) + headings.get("rate per mile calculation", []):
                height = max(word.height for word in trip + equipment + calculator)
                trip_top = min(word.y for word in trip)
                equipment_top = min(word.y for word in equipment)
                calculator_top = min(word.y for word in calculator)
                if (
                    equipment_top > trip_top + height * 2
                    and abs(equipment[0].x - trip[0].x) <= height * 4
                    and abs(calculator_top - trip_top) <= height * 2
                    and calculator[0].x > max(word.right for word in trip + equipment) + height * 4
                ):
                    candidates.append((trip, equipment, calculator, height))
    if len(candidates) != 1:
        return {}

    trip, equipment, calculator, height = candidates[0]
    left = min(trip[0].x, equipment[0].x) - height * 2
    divider = calculator[0].x - height * 2
    trip_top = min(word.y for word in trip)
    equipment_top = min(word.y for word in equipment)
    calculator_top = min(word.y for word in calculator)
    # The two anchor columns provide a conservative width estimate when a
    # full browser screenshot also contains a company column to the right.
    calculator_right = calculator[0].x + (calculator[0].x - trip[0].x)
    company_starts = [
        heading[0].x - height * 2
        for name in ("company", "company information")
        for heading in headings.get(name, [])
        if heading[0].x > max(word.right for word in calculator) + height * 4
        and abs(min(word.y for word in heading) - calculator_top) <= height * 4
    ]
    if company_starts:
        calculator_right = min(calculator_right, min(company_starts))

    def in_region(word: _Word, x_min: float, x_max: float, top: float, bottom: float) -> bool:
        return word.x >= x_min and word.right <= x_max and top <= word.middle_y < bottom

    def left_lines(top: float, bottom: float, join_row: bool = False) -> list[list[_Word]]:
        recovered = []
        selected_rows = _word_rows(word for line in source_lines for word in line
                                   if in_region(word, left, divider, top, bottom))
        for selected in selected_rows:
            fragments = [selected] if join_row else _row_fragments(selected)
            recovered.extend(fragments)
        return recovered

    layout = {"trip": left_lines(trip_top, equipment_top)}
    equipment_ends = [
        min(word.y for word in heading)
        for name in ("contact information", "comments")
        for heading in headings.get(name, [])
        if left <= heading[0].x < divider and min(word.y for word in heading) > equipment_top
    ]
    if equipment_ends:
        layout["equipment"] = left_lines(equipment_top, min(equipment_ends), join_row=True)

    calculator_ends = [
        min(word.y for word in heading)
        for heading in headings.get("market rates", [])
        if divider <= heading[0].x < calculator_right and min(word.y for word in heading) > calculator_top
    ]
    if calculator_ends:
        # Keep the engine's column order within this panel: row-major ordering
        # would separate the side-by-side Posted rate/Loaded miles labels from
        # their respective values. Only the Trip stop list needs row recovery.
        calculator_lines = [calculator]
        heading_words = set(calculator)
        for line in source_lines:
            selected = [
                word for word in line
                if word not in heading_words
                and in_region(word, divider, calculator_right, calculator_top, min(calculator_ends))
            ]
            if selected:
                calculator_lines.append(selected)
        layout["calculator"] = calculator_lines
    return layout


def _recover_layout(lines: Iterable[object]) -> dict[str, list[str]]:
    """Return parser-compatible text while keeping measured geometry separate."""
    return {name: [_join_words(row) for row in rows] for name, rows in _recover_panels(lines).items()}


def _span_words(row: list[_Word], start: int, end: int) -> list[_Word]:
    selected, pos = [], 0
    for word in row:
        if pos < end and pos + len(word.text) > start:
            selected.append(word)
        pos += len(word.text) + 1
    return selected


def _measured_words(lines: Iterable[object]) -> list[_Word]:
    words = []
    for line in lines:
        for word in getattr(line, "words", ()):
            try:
                rect = word.bounding_rect
                values = tuple(float(getattr(rect, name)) for name in ("x", "y", "width", "height"))
                if not all(math.isfinite(value) for value in values) or min(values[:2]) < 0 or min(values[2:]) <= 0:
                    continue
                text = str(word.text).strip()
                if text:
                    words.append(_Word(text, *values))
            except (AttributeError, TypeError, ValueError, OverflowError):
                continue
    return words


def _source_evidence(lines, panels, input_size, prepared_size):
    """Undo each resize axis exactly, including engine-limit rounding."""
    scale_x = input_size[0] / prepared_size[0]
    scale_y = input_size[1] / prepared_size[1]

    def export(words):
        result = []
        for word in words:
            left, top = word.x * scale_x, word.y * scale_y
            right = min(input_size[0], word.right * scale_x)
            bottom = min(input_size[1], (word.y + word.height) * scale_y)
            if 0 <= left < right and 0 <= top < bottom:
                result.append({"text": word.text, "rect": [left, top, right, bottom]})
        return result

    words = []
    for index, line in enumerate(lines):
        words.extend({**word, "line": index} for word in export(_measured_words([line])))
    return {
        "version": 1, "image_size": list(input_size), "words": words,
        "panels": {name: export(word for row in rows for word in row) for name, rows in panels.items()},
    }


def _verify_trip_dates(image, panels, recognize):
    """Verify a posted date from two local views; keep uncertain dates blank.

    Only measured Trip rows are eligible. Local OCR is independent of the raw
    transcript, which remains unchanged. Replacement words retain the local
    recognition's measured bounds in the prepared image coordinate system.
    """
    warnings = []
    for index, row in enumerate(panels.get("trip", [])):
        text = " ".join(word.text for word in row)
        dates = list(DATE.finditer(text))
        if len(dates) != 1:
            continue
        match = dates[0]
        original = _span_words(row, *match.span())
        if not original:
            continue
        readings = []
        for crop_words, factor in ((original, 3), (row, 2)):
            left = max(0, math.floor(min(word.x for word in crop_words) - 4))
            top = max(0, math.floor(min(word.y for word in crop_words) - 4))
            right = min(image.width, math.ceil(max(word.right for word in crop_words) + 4))
            bottom = min(image.height, math.ceil(max(word.y + word.height for word in crop_words) + 4))
            if right <= left or bottom <= top:
                readings.append(None)
                continue
            crop = image.crop((left, top, right, bottom))
            scale = min(factor, _MAX_SIDE / max(crop.size))
            crop = crop.resize((max(1, int(crop.width * scale)), max(1, int(crop.height * scale))), Image.Resampling.LANCZOS)
            scale_x = crop.width / (right - left)
            scale_y = crop.height / (bottom - top)
            try:
                local_words = _measured_words(recognize(crop))
                candidates = []
                for local_row in _word_rows(local_words):
                    local_text = " ".join(word.text for word in local_row)
                    for candidate in DATE.finditer(local_text):
                        if date_string_to_weekday(candidate.group()):
                            selected = _span_words(local_row, *candidate.span())
                            mapped = [_Word(word.text, left + word.x / scale_x, top + word.y / scale_y,
                                            word.width / scale_x, word.height / scale_y) for word in selected]
                            candidates.append((candidate.group(), mapped))
                keys = {_date_parts(value) for value, _ in candidates}
                readings.append(candidates[0] if len(keys) == 1 else None)
            except (RuntimeError, TimeoutError):
                readings.append(None)
        kept = [word for word in row if word not in original]
        if all(readings) and _date_parts(readings[0][0]) == _date_parts(readings[1][0]):
            kept.extend(readings[0][1])
        else:
            warnings.append("A Trip date could not be verified from the screenshot; review the date before copying.")
        panels["trip"][index] = sorted(kept, key=lambda word: word.x)
    return warnings


def _prepare_image(image: Image.Image, max_dimension: int) -> Image.Image:
    """Composite alpha, boost contrast, and stay inside the engine's limit."""
    if image.mode in ("RGBA", "LA") or "transparency" in image.info:
        rgba = image.convert("RGBA")
        background = Image.new("RGBA", rgba.size, "white")
        background.alpha_composite(rgba)
        gray = background.convert("L")
    else:
        gray = image.convert("L")
    mean_luma = ImageStat.Stat(gray).mean[0]
    hist = gray.histogram()
    total_px = sum(hist)
    dark_ratio = sum(hist[:90]) / total_px if total_px else 0.0
    if mean_luma < 105 and dark_ratio > 0.60:
        gray = ImageOps.invert(gray)
    gray = ImageOps.autocontrast(gray)
    longest = max(gray.size)
    if longest <= 0:
        raise ValueError("Image has no pixels")
    cap = min(_MAX_SIDE, int(max_dimension))
    if cap < 1:
        raise RuntimeError("Windows OCR reported an invalid image size limit")
    desired_scale = 3 if longest < 1300 else 2 if longest < 1900 else 1
    scale = min(desired_scale, cap / longest)
    if scale != 1:
        width, height = gray.size
        gray = gray.resize(
            (max(1, min(cap, int(width * scale))), max(1, min(cap, int(height * scale)))),
            Image.Resampling.LANCZOS,
        )
    return gray


def _recognize_bitmap(image, engine, deadline):
    # Direct SoftwareBitmap construction avoids the WinRT stream coroutine path,
    # whose await integration can stall in a packaged Python process.
    from winsdk.windows.foundation import AsyncStatus
    from winsdk.windows.graphics.imaging import BitmapAlphaMode, BitmapPixelFormat, SoftwareBitmap
    from winsdk.windows.security.cryptography import CryptographicBuffer
    if time.monotonic() >= deadline:
        raise TimeoutError("Windows OCR took too long. Try a smaller crop or image.")
    width, height = image.size
    buffer = CryptographicBuffer.create_from_byte_array(image.tobytes())
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        buffer, BitmapPixelFormat.GRAY8, width, height, BitmapAlphaMode.IGNORE
    )
    operation = engine.recognize_async(bitmap)
    while operation.status == AsyncStatus.STARTED:
        if time.monotonic() >= deadline:
            operation.cancel()
            raise TimeoutError("Windows OCR took too long. Try a smaller crop or image.")
        time.sleep(0.01)
    if operation.status != AsyncStatus.COMPLETED:
        if operation.status == AsyncStatus.CANCELED:
            raise RuntimeError("Windows OCR was canceled")
        raise RuntimeError(f"Windows OCR failed ({operation.status})")
    return list(operation.get_results().lines)


def _get_engine():
    from winsdk.windows.media.ocr import OcrEngine

    engine = OcrEngine.try_create_from_user_profile_languages()
    if engine is None:
        from winsdk.windows.globalization import Language

        engine = OcrEngine.try_create_from_language(Language("en-US"))
    if engine is None:
        raise RuntimeError("Windows OCR is unavailable. Install an OCR language pack in Windows Settings.")
    return engine, int(OcrEngine.max_image_dimension)


def _recognize(image_path: Path, engine=None, max_dimension: int | None = None) -> dict[str, object]:
    if not image_path.is_file():
        raise RuntimeError("The image file could not be found.")
    if image_path.stat().st_size > _MAX_IMAGE_FILE_BYTES:
        raise RuntimeError("This image file is too large for local OCR.")
    if engine is None or max_dimension is None:
        engine, max_dimension = _get_engine()
    with Image.open(image_path) as source:
        input_size = source.size
        if input_size[0] * input_size[1] > _MAX_IMAGE_PIXELS:
            raise RuntimeError("This image is too large. Crop or resize it below 80 megapixels.")
        prepared = _prepare_image(source, max_dimension)
    deadline = time.monotonic() + _OCR_SECONDS
    lines = _recognize_bitmap(prepared, engine, deadline)
    text = "\n".join(line.text for line in lines).strip()
    if not text:
        raise RuntimeError("Windows OCR found no text. Try a clearer image or crop.")
    recognized: dict[str, object] = {"text": text}
    panels = _recover_panels(lines)
    warnings = _verify_trip_dates(prepared, panels, lambda crop: _recognize_bitmap(crop, engine, deadline))
    if panels:
        recognized["layout"] = {name: [_join_words(row) for row in rows if row] for name, rows in panels.items()}
    recognized["source_evidence"] = _source_evidence(lines, panels, input_size, prepared.size)
    if warnings:
        recognized["source_evidence"]["warnings"] = list(dict.fromkeys(warnings))
    return recognized


def _write_json_atomic(output_path: Path, payload: dict) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{output_path.stem}-", suffix=".tmp", dir=str(output_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False)
            handle.flush()
        os.replace(tmp_path, output_path)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def run_ocr_file(
    image_path: str | Path,
    output_json_path: str | Path,
    *,
    engine=None,
    max_dimension: int | None = None,
) -> int:
    """Write one JSON result and return 0 on success or 1 on failure."""
    output_path = Path(output_json_path)
    try:
        if engine is not None and max_dimension is not None:
            recognized = _recognize(Path(image_path), engine=engine, max_dimension=max_dimension)
        else:
            recognized = _recognize(Path(image_path))
        payload = dict(recognized) if isinstance(recognized, dict) else {"text": recognized}
        payload["engine"] = ENGINE_NAME
        status = 0
    except Exception as exc:
        message = " ".join(str(exc or type(exc).__name__).splitlines()).strip()[:400]
        payload = {"error": message or type(exc).__name__}
        status = 1
    try:
        _write_json_atomic(output_path, payload)
    except OSError as exc:
        print(f"Unable to write OCR result: {exc}", file=sys.stderr)
        return 1
    return status


def run_daemon() -> int:
    """Persistent isolated worker loop communicating via line-delimited JSON on stdin/stdout."""
    engine = None
    max_dimension = None
    try:
        engine, max_dimension = _get_engine()
    except Exception:
        engine = None
        max_dimension = None

    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except ValueError:
            continue
        if not isinstance(request, dict):
            continue
        if request.get("cmd") == "quit":
            break
        seq = request.get("id")
        image = request.get("image")
        output = request.get("output")
        if seq is None or not isinstance(image, str) or not isinstance(output, str):
            continue
        if engine is None or max_dimension is None:
            try:
                engine, max_dimension = _get_engine()
            except Exception:
                pass
        code = run_ocr_file(image, output, engine=engine, max_dimension=max_dimension)
        sys.stdout.write(json.dumps({"id": seq, "code": code}) + "\n")
        sys.stdout.flush()
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ["--daemon"]:
        return run_daemon()
    if len(args) != 2:
        print("Usage: ocr_worker.py IMAGE OUTPUT_JSON", file=sys.stderr)
        return 2
    return run_ocr_file(args[0], args[1])


if __name__ == "__main__":
    raise SystemExit(main())
