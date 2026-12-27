# Contributing

Open a GitHub issue with the app version, Windows version, steps to reproduce, expected result and observed result. Use invented loads and example.com addresses. Keep screenshots of live postings, contacts, reference numbers, drafts, exports and clipboard history private.

For code changes, follow the [Windows setup](README.md#build-from-source) and run the full test suite. Include a small synthetic regression case for a bug fix. Keep one change per pull request and describe what you tested.

- `load_parser.py` extracts fields and posting details.
- `core.py` validates values and formats offers.
- `ocr_worker.py` runs Windows OCR in a separate process.
- `source_evidence.py` maps extracted values to image coordinates.
- `main.py`, `dialogs.py` and `ui_components.py` implement the interface and workflow.
- `storage.py` manages local files.

For releases, package a fresh build with the notices in [THIRD_PARTY.md](THIRD_PARTY.md). Never ZIP an installation that has been used for dispatch. Test an extracted copy and publish a SHA-256 checksum with it.
