# DAT Offer Builder

Turn a freight posting into a load offer you can check and copy. Paste a screenshot or text, review pickup and delivery times, compare all-in and loaded rates per mile, then copy the offer into your dispatch conversation.

**[Download for Windows x64](https://github.com/RHT2030/DATOfferBuilder/releases/latest/download/DATOfferBuilder-Windows-x64.zip)** · [Website](https://rht2030.github.io/DATOfferBuilder/) · [Release notes and checksum](https://github.com/RHT2030/DATOfferBuilder/releases/latest) · [Build from source](#build-from-source)

![Example load showing the route, schedule, deadhead, rate controls and offer preview](docs/review.png)

[Code signing policy](https://rht2030.github.io/DATOfferBuilder/signing.html) · [Privacy policy](https://rht2030.github.io/DATOfferBuilder/privacy.html)

## Get started

1. On Windows 10 or 11 x64, extract the **entire ZIP** to a writable folder. Open `DATOfferBuilder.exe` and keep `_internal` beside it. The portable download includes Python and Qt. The executable is unsigned.
2. Click **Paste screenshot**, **Browse image** or **Snip screen**. You can also paste copied posting text with **Ctrl+V** while outside an editable field.
3. Check the route, times, weight, commodity, mileage and rate against the posting. For screenshots, click a field to see its source when available. OCR can misread details. Missing or conflicting values need review.
4. Adjust **Max rate** with the quick buttons or enter a per-mile target such as `@2.50`. Select **Review & copy** to put the offer on the clipboard. The app never sends an offer for you.

Screenshot recognition uses Windows OCR. If it is unavailable, check the OCR language feature under Windows language options. Pasted text and manual entry work without OCR. The first scan starts a local worker that closes after two idle minutes.

### Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| Ctrl+O | Open an image |
| Ctrl+R | Rescan a selection and keep manual edits |
| Ctrl+Shift+Z | Restore the previous load |
| Ctrl+Enter | Review and copy |
| Ctrl+S / Ctrl+D | Save a draft / open drafts |
| Ctrl+H | Search, reopen or export copied offers |
| Ctrl+N | Start a new load |
| Esc | Cancel recognition or stop waiting for a snip |

## Local data and updates

The app processes load details locally. **Auto-watch** scans new clipboard images when enabled. Windows clipboard history, sync and software that backs up your folder have their own controls.

Preferences, optional drafts, copied offers and the last working session are stored as unencrypted JSON in `data` beside the app. You can turn off session restore and clear history in Settings. Clear history leaves saved drafts intact. Keep private data out of public issues and shared ZIPs.

To upgrade, close the app, back up `data`, and extract the new release into a fresh folder. Copy only your existing `data` folder beside the new executable. Verify the update before removing your backup.

To uninstall the portable version, close it and remove its extracted folder after backing up any records you want to keep. Remove any shortcuts you created. Store test builds use a separate per-user LocalState folder. Windows removes that local data on uninstall.

## Build from source

Use 64-bit Python 3.11 and PowerShell on Windows. Run these commands from the repository root.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.\.venv\Scripts\python.exe main.py
```

To run the tests or build the portable folder, use the following commands. The build reruns the tests and writes to a new directory under `releases`.

```powershell
.\.venv\Scripts\python.exe -B -m pytest tests -q -p no:cacheprovider
.\build.ps1
```

See the [MSIX packaging instructions](distribution/README.md) for Microsoft Store builds. See [contributing](CONTRIBUTING.md) for the test data policy. The application code is available under the [MIT License](LICENSE). See [third-party notices](THIRD_PARTY.md) for runtime and font licenses.

Created by Rahmat Rezaei. This independent project is unaffiliated with DAT Freight & Analytics.
