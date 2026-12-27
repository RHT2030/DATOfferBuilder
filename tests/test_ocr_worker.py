"""Worker result contract and image size guard without requiring an OCR pack."""

import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

import ocr_worker
from ocr_worker import _Word, _prepare_image, _recover_layout, _verify_trip_dates, main, run_daemon, run_ocr_file


def ocr_line(text, x, y, *, height=12, word_gap=4):
    words = []
    for token in text.split():
        width = max(4, len(token) * 6)
        words.append(SimpleNamespace(
            text=token,
            bounding_rect=SimpleNamespace(x=x, y=y, width=width, height=height),
        ))
        x += width + word_gap
    return SimpleNamespace(text=text, words=words)


def panel_lines(dx=0, dy=0):
    """An offset two-column panel in deliberately scrambled OCR line order."""
    def line(text, x, y):
        return ocr_line(text, x + dx, y + dy)

    return [
        line("Search: Atlanta, GA", 20, 5),
        line("Trip", 20, 35),
        line("Greensboro,", 30, 65),
        line("Nov 18", 30, 90),
        line("ready now", 30, 110),
        line("Nashville, TN (23)", 30, 140),
        line("RATE CALCULATOR", 500, 35),
        line("Posted rate", 510, 65),
        line("$1,200", 510, 90),
        line("Loaded miles", 710, 65),
        line("462", 710, 90),
        line("0700", 30, 160),
        line("Equipment", 30, 200),
        line("Load", 30, 225),
        line("Weight", 30, 245),
        line("Commodity", 30, 265),
        line("Full", 150, 225),
        line("43,000 lbs", 150, 245),
        line("FAK", 150, 265),
        line("CONTACT INFORMATION", 30, 300),
        line("COMMENTS", 30, 340),
        line("deliver 0800-1600", 30, 360),
        line("MARKET RATES Powered by DAT iQ", 500, 300),
        line("$9,999", 510, 330),
        line("-", 58, 160),
        line("1500", 68, 160),
        line("NC (85)", 100, 65),
    ]


class OcrWorkerTests(unittest.TestCase):
    def test_success_and_failure_are_structured_json(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "result.json"
            with patch("ocr_worker._recognize", return_value="Pickup\nDelivery"):
                self.assertEqual(run_ocr_file("ignored.png", output), 0)
            self.assertEqual(
                json.loads(output.read_text(encoding="utf-8")),
                {"text": "Pickup\nDelivery", "engine": "Windows built-in OCR"},
            )
            with patch("ocr_worker._recognize", side_effect=RuntimeError("No text found")):
                self.assertEqual(run_ocr_file("ignored.png", output), 1)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), {"error": "No text found"})

    def test_cli_rejects_missing_paths(self):
        self.assertEqual(main([]), 2)

    def test_preprocessing_respects_both_limits(self):
        image = Image.new("RGBA", (1299, 100), (0, 0, 0, 0))
        prepared = _prepare_image(image, 3000)
        self.assertEqual(prepared.mode, "L")
        self.assertLessEqual(max(prepared.size), 3000)
        self.assertEqual(prepared.getpixel((0, 0)), 255)

    def test_layout_is_preserved_in_worker_json_without_replacing_raw_text(self):
        recognized = {"text": "raw interleaved transcript", "layout": {"trip": ["Trip", "Nashville, TN", "0700-1500"]}}
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "result.json"
            with patch("ocr_worker._recognize", return_value=recognized):
                self.assertEqual(run_ocr_file("ignored.png", output), 0)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")), {
                **recognized, "engine": "Windows built-in OCR",
            })

    def test_recovers_stop_rows_and_split_appointment_words(self):
        layout = _recover_layout(panel_lines())
        self.assertEqual(layout["trip"], [
            "Trip", "Greensboro, NC (85)", "Nov 18", "ready now", "Nashville, TN (23)", "0700-1500",
        ])
        self.assertEqual(layout["equipment"], ["Equipment", "Load Full", "Weight 43,000 lbs", "Commodity FAK"])
        self.assertEqual(layout["calculator"], ["RATE CALCULATOR", "Posted rate", "$1,200", "Loaded miles", "462"])

    def test_uses_heading_offsets_instead_of_page_midpoint(self):
        lines = panel_lines(dx=1800, dy=950)
        lines.extend([
            ocr_line("Navigation", 10, 985),
            ocr_line("Wrongtown, TX", 10, 1090),
            ocr_line("0300-0400", 10, 1110),
        ])
        self.assertEqual(_recover_layout(lines), _recover_layout(panel_lines()))

    def test_splits_a_single_ocr_line_spanning_both_columns(self):
        lines = panel_lines()
        pickup = lines[2]
        posted_rate = lines[7]
        pickup.words.extend(posted_rate.words)
        pickup.text += " " + posted_rate.text
        lines.remove(posted_rate)
        layout = _recover_layout(lines)
        self.assertIn("Greensboro, NC (85)", layout["trip"])
        self.assertNotIn("Posted rate", "\n".join(layout["trip"]))
        self.assertIn("Posted rate", layout["calculator"])
        self.assertEqual(layout["calculator"][0], "RATE CALCULATOR")

    def test_geometry_or_heading_gaps_fall_back_without_layout(self):
        self.assertEqual(_recover_layout([SimpleNamespace(text="Trip")]), {})
        lines = panel_lines()
        lines[11].words[0].bounding_rect.width = float("nan")
        self.assertEqual(_recover_layout(lines), {})
        self.assertEqual(_recover_layout([line for line in panel_lines() if line.text != "Equipment"]), {})
        self.assertEqual(_recover_layout([line for line in panel_lines() if line.text != "RATE CALCULATOR"]), {})

    def test_stacked_panels_or_ambiguous_headings_are_not_treated_as_columns(self):
        lines = panel_lines()
        lines[6] = ocr_line("RATE CALCULATOR", 20, 400)
        self.assertEqual(_recover_layout(lines), {})
        lines = panel_lines()
        lines.append(ocr_line("Trip", 20, 40))
        self.assertEqual(_recover_layout(lines), {})

    def test_optional_sections_require_their_own_end_heading(self):
        lines = [line for line in panel_lines() if line.text not in {
            "CONTACT INFORMATION", "COMMENTS", "MARKET RATES Powered by DAT iQ",
        }]
        self.assertEqual(set(_recover_layout(lines)), {"trip"})

    def test_company_column_does_not_leak_into_calculator(self):
        lines = panel_lines()
        lines.extend([
            ocr_line("Company", 850, 35),
            ocr_line("Posted rate", 850, 65),
            ocr_line("$9,999", 850, 90),
            ocr_line("Contact", 850, 120),
        ])
        calculator = _recover_layout(lines)["calculator"]
        self.assertNotIn("Company", calculator)
        self.assertNotIn("$9,999", calculator)
        self.assertEqual(calculator.count("Posted rate"), 1)

    def test_dark_mode_screenshot_is_inverted_while_light_mode_is_not(self):
        dark_img = Image.new("RGB", (200, 100), (24, 28, 36))
        prepared_dark = _prepare_image(dark_img, 3000)
        self.assertGreater(prepared_dark.getpixel((10, 10)), 200)

        light_img = Image.new("RGB", (200, 100), (240, 244, 250))
        prepared_light = _prepare_image(light_img, 3000)
        self.assertGreater(prepared_light.getpixel((10, 10)), 200)

    def test_verify_trip_dates_skips_zero_area_crop_safely(self):
        panels = {"trip": [[_Word("2026-11-16", 500, 500, 20, 10)]]}
        warnings = _verify_trip_dates(Image.new("L", (100, 100)), panels, lambda crop: [])
        self.assertTrue(warnings)

    def test_oversized_image_is_rejected_and_error_is_sanitized(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "result.json"
            with patch("ocr_worker._recognize", side_effect=RuntimeError("Line 1\nLine 2\n" + "a" * 500)):
                self.assertEqual(run_ocr_file("ignored.png", output), 1)
            payload = json.loads(output.read_text(encoding="utf-8"))
            self.assertNotIn("\n", payload["error"])
            self.assertLessEqual(len(payload["error"]), 400)

            big = Image.new("L", (10000, 9000))
            big_path = Path(folder) / "big.png"
            big_path.write_bytes(b"fake")
            with patch.object(ocr_worker, "_get_engine", return_value=(object(), 3800)), \
                 patch("ocr_worker.Image.open", return_value=big):
                self.assertEqual(run_ocr_file(big_path, output), 1)
            self.assertIn("too large", json.loads(output.read_text(encoding="utf-8"))["error"].lower())

    def test_daemon_handles_multiple_requests_and_quit(self):
        with tempfile.TemporaryDirectory() as folder:
            out1 = Path(folder) / "r1.json"
            out2 = Path(folder) / "r2.json"
            stdin = io.StringIO(
                json.dumps({"id": 1, "image": "one.png", "output": str(out1)}) + "\n"
                + json.dumps({"id": 2, "image": "two.png", "output": str(out2)}) + "\n"
                + json.dumps({"cmd": "quit"}) + "\n"
            )
            stdout = io.StringIO()
            fake_engine = object()
            calls = []

            def fake_recognize(path, engine=None, max_dimension=None):
                calls.append((Path(path).name, engine is fake_engine, max_dimension))
                return {"text": f"OK {Path(path).name}"}

            with patch("ocr_worker._get_engine", return_value=(fake_engine, 3800)), \
                 patch("ocr_worker._recognize", side_effect=fake_recognize), \
                 patch("sys.stdin", stdin), patch("sys.stdout", stdout):
                self.assertEqual(run_daemon(), 0)

            responses = [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]
            self.assertEqual(responses, [{"id": 1, "code": 0}, {"id": 2, "code": 0}])
            self.assertEqual(calls, [("one.png", True, 3800), ("two.png", True, 3800)])
            self.assertEqual(json.loads(out1.read_text(encoding="utf-8"))["text"], "OK one.png")
            self.assertEqual(json.loads(out2.read_text(encoding="utf-8"))["text"], "OK two.png")


if __name__ == "__main__":
    unittest.main()
