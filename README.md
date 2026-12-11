# Stray iOS Launcher

A Windows launcher for preparing **your own** Stray Mac game files for an iOS build.

It asks for `Stray.app` (or the `Stray_v1.6.dmg`), checks that it is the **arm64** Mac build,
extracts the ICU localization tree from the PAKs, and writes an iPhone-ready config set plus
the exact GitHub Actions commands for the macOS-only conversion step.

## What it does

1. Accepts `Stray.app` or a `.dmg` (extracts with 7-Zip).
2. Validates:
   - `Contents/MacOS/Stray-Mac-Shipping` exists and is **arm64**
   - version from `Info.plist`
   - the four Unreal PAK files
3. Extracts `Engine/Content/Internationalization/icudt64l` with `repak` (3,463 files / ~22 MB for v1.6).
4. Generates:
   - `configs/Engine.ini` - iPhone 13 profiles (540p/30, 720p/30, research baseline)
   - `configs/GameUserSettings.ini`
   - `manifest.json`
   - `ci-commands.md` - shim build, unsigned conversion, IPA packaging, install

It does **not** build the IPA by itself: the conversion tools (`vtool`, `codesign`,
`install_name_tool`, iOS SDK) are macOS-only. The repo's GitHub Actions workflow runs them.
The launcher's job is to make the input correct and reproducible.

## Requirements

- Windows 10/11, Python 3.10+
- 7-Zip (only if you give it a `.dmg`): `winget install 7zip.7zip`
- `repak`: `python -m pip install repak`
- Your own legally purchased copy of Stray for macOS

## Usage

```powershell
# GUI
python stray_launcher.py

# CLI
python stray_launcher.py --prepare --source "D:\Stray_v1.6.dmg" --out build\stray --profile iphone13-safe

# validate only
python stray_launcher.py --check --source "D:\Stray_v1.6_dmg\Stray.app"
```

Profiles:

| Profile | Resolution | FPS | Use |
|---|---|---|---|
| `iphone13-safe` | 960x540 | 30 | first attempt on a 4 GB iPhone 13 |
| `iphone13-balanced` | 1280x720 | 30 | if memory allows |
| `baseline` | 1536x864 | 60 | the research project's settings on recent Pro iPhones |

## Output

```
build/stray/
  manifest.json
  ci-commands.md
  configs/Engine.ini
  configs/GameUserSettings.ini
  icu/StrayICU/icudt64l/...
```

## Legal

Use your own game copy. Never redistribute game files, keys, converted apps or IPAs.
No DRM or store-check bypass.
