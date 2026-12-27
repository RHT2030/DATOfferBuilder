# Third-party notices

The MIT license in this repository covers the application. The Windows distribution also includes software under separate licenses. The portable ZIP includes license texts in `licenses` and font licenses alongside the fonts.

## Qt and Python bindings

This release uses unmodified shared Qt libraries, PySide6 Essentials and Shiboken6 6.12.0 under the [GNU LGPL v3](https://www.gnu.org/licenses/lgpl-3.0.html), which incorporates the [GNU GPL v3](https://www.gnu.org/licenses/gpl-3.0.html). Copyright The Qt Company Ltd. and other contributors. You may modify and replace these libraries and reverse engineer the application to debug changes to them. Keep compatible replacement DLLs, plugins and Python bindings in their original locations under `_internal`.

Corresponding upstream sources for this version are available here.

- [Qt Base](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/qtbase-everywhere-src-6.12.0.tar.xz) · [Qt SVG](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/qtsvg-everywhere-src-6.12.0.tar.xz) · [Qt translations](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/qttranslations-everywhere-src-6.12.0.tar.xz) · [Qt Image Formats](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/qtimageformats-everywhere-src-6.12.0.tar.xz) · [Additional modules](https://download.qt.io/archive/qt/6.12/6.12.0/submodules/)
- [PySide and Shiboken source](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.12.0-src/pyside-setup-everywhere-src-6.12.0.tar.xz) · [Build instructions](https://doc.qt.io/qtforpython-6/building_from_source/index.html)
- [Qt licensing and third-party attributions](https://doc.qt.io/qt-6/licensing.html)

## Other components

| Component | License or notice |
| --- | --- |
| CPython 3.11 | [Python license and included notices](https://docs.python.org/3.11/license.html) |
| Pillow 13.0.0 | [MIT-CMU and bundled libraries](https://github.com/python-pillow/Pillow/blob/13.0.0/LICENSE) |
| winsdk 1.0.0b10 | [MIT](https://github.com/pywinrt/python-winsdk) |
| PyInstaller bootloader | [GPL with distribution exception](https://pyinstaller.org/en/stable/license.html) |
| Inter and JetBrains Mono | SIL Open Font License 1.1, [Inter](assets/fonts/Inter-OFL.txt) and [JetBrains Mono](assets/fonts/JetBrainsMono-OFL.txt) |
| OpenSSL | [Apache License 2.0](https://www.openssl.org/source/license.html) |
| Microsoft Visual C++ runtime and Universal CRT | Microsoft redistributable components, copyright Microsoft Corporation |

Windows OCR is supplied by the operating system.
