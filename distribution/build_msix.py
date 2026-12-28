"""Create an unsigned x64 MSIX from a fresh folder build. Never stage a user's data."""
import argparse
from pathlib import Path
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from PIL import Image
import pefile

ROOT = Path(__file__).resolve().parents[1]


def package(args):
    source = args.build.resolve(strict=True)
    if {p.name for p in source.iterdir()} != {"DATOfferBuilder.exe", "_internal"}:
        raise SystemExit("Expected a fresh PyInstaller folder with just the EXE and _internal.")
    for entry in source.rglob("*"):
        if entry.relative_to(source).as_posix() == "_internal/winsdk/windows/data" and not entry.is_symlink():
            continue  # WinRT namespace shipped by the SDK, not user records.
        if entry.is_symlink() or entry.name.lower() in {"data", "drafts", "history", ".env"}:
            raise SystemExit("Unexpected link or private data in input.")
    exe = source / "DATOfferBuilder.exe"
    with pefile.PE(str(exe)) as binary:
        info = binary.FileInfo[0][0].StringTable[0].entries
        version = info[b"ProductVersion"].decode("ascii")
        if (binary.FILE_HEADER.Machine != 0x8664 or info[b"ProductName"] != b"DAT Offer Builder"
                or info[b"FileVersion"] != info[b"ProductVersion"]
                or not re.fullmatch(r"[1-9][0-9]*\.[0-9]+\.[0-9]+", version)
                or f"APP_VERSION = '{version}'" not in (ROOT / "main.py").read_text("utf8")):
            raise SystemExit("Build metadata differs from the current x64 application.")
    if args.test:
        if any((args.identity, args.publisher, args.display_name)):
            raise SystemExit("Do not combine --test and Store credentials.")
        args.identity = "RHT2030.DATOfferBuilder.Test"
        args.publisher = "CN=DATOfferBuilderTest"
        args.display_name = "RHT2030 Test"
    elif (not re.fullmatch(r"[A-Za-z0-9.-]{3,50}", args.identity or "")
          or not (args.publisher or "").startswith("CN=") or not (args.display_name or "").strip()
          or args.publisher == "CN=DATOfferBuilderTest"):
        raise SystemExit("Supply all three Partner Center identity fields or use --test.")

    out = args.output.resolve()
    if source in out.parents:
        raise SystemExit("Choose a new output folder outside the app.")
    out.mkdir(parents=True, exist_ok=False)
    stage = out / "package"
    shutil.copytree(source, stage / "App")
    for name in ["LICENSE", "THIRD_PARTY.md"]:
        shutil.copy2(ROOT / name, stage / name)
    shutil.copytree(ROOT / "distribution/licenses", stage / "licenses")
    logos = stage / "Assets"
    logos.mkdir()
    listing = out / "listing"
    listing.mkdir()
    with Image.open(ROOT / "assets/app.ico") as ico:
        icon = ico.convert("RGBA")
        for name, size in [("Small", 44), ("Medium", 150), ("Store", 50)]:
            icon.resize((size, size), Image.Resampling.LANCZOS).save(logos / (name + ".png"))
        icon.resize((300, 300), Image.Resampling.LANCZOS).save(listing / "Tile.png")
    shutil.copyfile(ROOT / "docs/review.png", listing / "Review.png")
    shutil.copyfile(ROOT / "distribution/listing.md", listing / "Listing.md")
    manifest = ET.parse(ROOT / "distribution/AppxManifest.xml")
    manifest.find("{*}Identity").attrib.update(
        Name=args.identity, Publisher=args.publisher, Version=version + ".0")
    manifest.find("{*}Properties/{*}PublisherDisplayName").text = args.display_name
    if args.test:
        manifest.find("{*}Properties/{*}DisplayName").text += " Test"
        manifest.find(".//{*}VisualElements").set("DisplayName", "DAT Offer Builder Test")
    for prefix, uri in [("", "http://schemas.microsoft.com/appx/manifest/foundation/windows10"),
                        ("uap", "http://schemas.microsoft.com/appx/manifest/uap/windows10"),
                        ("rescap", "http://schemas.microsoft.com/appx/manifest/foundation/windows10/restrictedcapabilities")]:
        ET.register_namespace(prefix, uri)
    manifest.write(stage / "AppxManifest.xml", encoding="utf-8", xml_declaration=True)
    label = "TEST" if args.test else "Store"
    target = out / f"DATOfferBuilder-{version}-{label}-x64.msix"
    subprocess.run([args.makeappx, "pack", "/d", stage, "/p", target, "/no"], check=True)
    with ZipFile(target) as bundle:
        if bundle.testzip() or bundle.read("App/DATOfferBuilder.exe") != exe.read_bytes():
            raise SystemExit("The packed executable failed verification.")
    print("Unsigned package verified:", target)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--makeappx", default="MakeAppx.exe")
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--identity")
    parser.add_argument("--publisher")
    parser.add_argument("--display-name")
    package(parser.parse_args())
