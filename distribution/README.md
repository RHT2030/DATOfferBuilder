# Microsoft Store package

Build a fresh Windows x64 folder with the main README instructions. Install the Windows SDK with MakeAppx.exe and put its x64 tools directory on PATH, or pass the executable path with `--makeappx`. Use a new destination for each build. Only supply the untouched PyInstaller output, never an installation containing local records.

```powershell
$python = ".\.venv\Scripts\python.exe"
$build = (Get-ChildItem releases -Directory | Sort-Object Name -Descending | Select-Object -First 1).FullName
& $python -B distribution/build_msix.py "$build\DATOfferBuilder" "$build\preview" --test
```

The preview has a temporary identity and no signature. Use it to inspect the package, assets and manifest. It is not a Store submission or a trusted sideload installer. Keep the test identity out of production.

Reserve the product name in [Partner Center](https://partner.microsoft.com/dashboard/windows/overview). Copy the exact Name, Publisher and PublisherDisplayName from Product management → Product identity. Confirm the reserved display name is DAT Offer Builder. Build again using these values.

```powershell
$name = Read-Host 'Package/Identity/Name'
$publisher = Read-Host 'Package/Identity/Publisher'
$display = Read-Host 'Package/Properties/PublisherDisplayName'
& $python -B distribution/build_msix.py "$build\DATOfferBuilder" "$build\store" --identity $name --publisher $publisher --display-name $display
```

Review the [listing draft](listing.md), support contact, rights to the product name, license notices and the full-trust capability explanation. Complete the account verification, age rating and privacy declarations in Partner Center. Use only the production MSIX for the submission. Validate install, launch, copy, OCR, save, restore and uninstall with a signed test flight before public rollout. The Store package uses LocalState/data, separate from the portable installation. Resetting or removing the Store app can erase that local data.

For a new release, update APP_VERSION, distribution/version.txt, the bundled licenses and listing. Keep the Store revision at zero. See [Microsoft package requirements](https://learn.microsoft.com/en-us/windows/apps/publish/publish-your-app/msix/app-package-requirements).

## GitHub releases

The Windows workflow builds the main branch after testing it and uploads an unsigned executable as a short-lived Actions artifact. It never signs or publishes a release. The project owner must configure the SignPath account after approval, restrict the product name, filename and version, require manual approval and verify the signed file before replacing the matching executable in a clean portable distribution. Do not sign third-party files. Publish a fresh checksum for the final ZIP.
