#!/usr/bin/env python3
"""Stray iOS Launcher.

Pick the Mac version of Stray that you own, validate it, extract the ICU
data, and generate an iPhone-ready config set plus the exact GitHub Actions
commands. The macOS-only conversion runs on a macOS runner.

GUI:  python stray_launcher.py
CLI:  python stray_launcher.py --prepare --source "D:\\Stray_v1.6.dmg" --out build\\stray
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import plistlib
import queue
import re
import shutil
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

LAUNCHER_VERSION = "0.1.0"
EXE_NAME = "Stray-Mac-Shipping"
ICU_PREFIX = "Engine/Content/Internationalization/icudt64l/"
HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE.parent / "build" / "stray"
DEFAULT_BUNDLE_ID = "com.subq.strayios"

# Mirrors ios-porting/stray-ios/configs/Engine.ini.template
ENGINE_BASE = """[Core.System]
Paths=../../../Engine/Content
Paths=%GAMEDIR%Content
Paths=../../../Engine/Plugins/2D/Paper2D/Content
Paths=../../../Hk_project/Plugins/GFur/Content
Paths=../../../Hk_project/Plugins/BlueManVehicles/Content
Paths=../../../Hk_project/Plugins/GamepadUMGPlugin/Content
Paths=../../../Hk_project/Plugins/SimpleHMD/Content
Paths=../../../Hk_project/Plugins/AnimationBudgetAllocator/Content
Paths=../../../Hk_project/Plugins/ApexDestruction/Content
Paths=../../../Hk_project/Plugins/SignificanceManager/Content
Paths=../../../Hk_project/Plugins/HkInput/Content
Paths=../../../Hk_project/Plugins/OnlineSubsystem/Content
Paths=../../../Hk_project/Plugins/OnlineSubsystemUtils/Content
Paths=../../../Hk_project/Plugins/OnlineSubsystemSteam/Content
Paths=../../../Hk_project/Plugins/Wwise/Content
Paths=../../../Engine/Plugins/Developer/Concert/ConcertSync/ConcertSyncClient/Content
Paths=../../../Engine/Plugins/Enterprise/DatasmithContent/Content
Paths=../../../Engine/Plugins/MagicLeap/MagicLeap/Content
Paths=../../../Engine/Plugins/Media/MediaCompositing/Content
Paths=../../../Engine/Plugins/Editor/SpeedTreeImporter/Content
Paths=../../../Hk_project/Plugins/AutoSettings/Content
Paths=../../../Hk_project/Plugins/FSR/Content
Paths=../../../Hk_project/Plugins/HkPlatformTools/Content
Paths=../../../Hk_project/Plugins/BinkMedia/Content

[SystemSettings]
; Disable hardware occlusion queries and HZB occlusion to avoid GPU synchronization stall
r.HZBOcclusion=0
r.AllowOcclusionQueries=0

; Render scene early depth pass
r.EarlyZPass=1

; Exposure bias settings (compensates for dynamic exposure stalls)
r.EyeAdaptation.ExposureBias=1.6
DefaultFeatureAutoExposureBias=1.6

; Texture streaming pool configuration
r.TextureStreaming=1
r.Streaming.PoolSize=2048
r.Streaming.FullyLoadUsedTextures=1

; Force fallback from SubsurfaceProfile to Lambertian DefaultLit for troubleshooting
r.SubsurfaceScattering=0

[PlatformCrypto]
PlatformRequiresCrypto=False
"""

# Mirrors ios-porting/stray-ios/configs/GameUserSettings.ini.template
GAME_USER_BASE = """[/Script/Hk_project.HKGameUserSettings]
bUseVSync=False
bUseDynamicResolution=False
ResolutionSizeX=1536
ResolutionSizeY=864
LastUserConfirmedResolutionSizeX=1536
LastUserConfirmedResolutionSizeY=864
WindowMode=0
LastConfirmedWindowMode=0
FrameRateLimit=60.000000
AudioQualityLevel=0
LastConfirmedAudioQualityLevel=0
MeshQuality=2
ScreenPercentage=100
SteamDeckScreenPercentage=80
SteamDeckEffectsQuality=1
SteamDeckShadowQuality=1
SteamDeckMeshQuality=2
SteamDeckTextureQuality=2

[ScalabilityGroups]
sg.ResolutionQuality=100.000000
sg.ViewDistanceQuality=2
sg.AntiAliasingQuality=2
sg.ShadowQuality=1
sg.PostProcessQuality=2
sg.TextureQuality=2
sg.EffectsQuality=1
sg.FoliageQuality=1
sg.ShadingQuality=1
"""

PROFILES = {
    "iphone13-safe": {
        "label": "iPhone 13 - safe (540p, 30 fps, lowest)",
        "resolution": (960, 540),
        "resolution_quality": 50,
        "frame_rate": 30,
        "scalability": {
            "ViewDistanceQuality": 1, "AntiAliasingQuality": 0, "ShadowQuality": 0,
            "PostProcessQuality": 0, "TextureQuality": 1, "EffectsQuality": 0,
            "FoliageQuality": 0, "ShadingQuality": 0,
        },
        "game_settings": {
            "MeshQuality": 0, "ScreenPercentage": 50,
            "SteamDeckScreenPercentage": 50, "SteamDeckEffectsQuality": 0,
            "SteamDeckShadowQuality": 0, "SteamDeckMeshQuality": 0,
            "SteamDeckTextureQuality": 0,
        },
        "system": {
            "r.ScreenPercentage": 50,
            "r.SSS.Scale": 0,
            "r.SSS.Quality": 0,
            "r.SSS.SampleSet": 0,
            "r.Streaming.PoolSize": 512,
            "r.Streaming.FullyLoadUsedTextures": 0,
            "r.Streaming.MipBias": 1,
            "r.ShadowQuality": 0,
            "r.Shadow.MaxResolution": 512,
            "r.Shadow.DistanceScale": 0.5,
            "r.SSR.Quality": 0,
            "r.AmbientOcclusionLevels": 0,
            "r.DepthOfFieldQuality": 0,
            "r.BloomQuality": 0,
            "r.LightShafts": 0,
            "r.ViewDistanceScale": 0.5,
            "t.MaxFPS": 30,
        },
    },
    "iphone13-balanced": {
        "label": "iPhone 13 - balanced (720p, 30 fps)",
        "resolution": (1280, 720),
        "resolution_quality": 66,
        "frame_rate": 30,
        "scalability": {
            "ViewDistanceQuality": 1, "AntiAliasingQuality": 1, "ShadowQuality": 1,
            "PostProcessQuality": 1, "TextureQuality": 2, "EffectsQuality": 1,
            "FoliageQuality": 1, "ShadingQuality": 1,
        },
        "game_settings": {
            "MeshQuality": 1, "ScreenPercentage": 66,
            "SteamDeckScreenPercentage": 60, "SteamDeckEffectsQuality": 1,
            "SteamDeckShadowQuality": 0, "SteamDeckMeshQuality": 1,
            "SteamDeckTextureQuality": 1,
        },
        "system": {
            "r.ScreenPercentage": 66,
            "r.Streaming.PoolSize": 768,
            "r.Streaming.FullyLoadUsedTextures": 0,
            "r.Streaming.MipBias": 1,
            "r.ShadowQuality": 1,
            "r.Shadow.MaxResolution": 1024,
            "r.Shadow.DistanceScale": 0.7,
            "r.SSR.Quality": 0,
            "r.AmbientOcclusionLevels": 0,
            "r.DepthOfFieldQuality": 0,
            "r.BloomQuality": 1,
            "r.ViewDistanceScale": 0.75,
            "t.MaxFPS": 30,
        },
    },
    "baseline": {
        "label": "Research baseline (1536x864, 60 fps)",
        "resolution": (1536, 864),
        "resolution_quality": 100,
        "frame_rate": 60,
        "scalability": {
            "ViewDistanceQuality": 2, "AntiAliasingQuality": 2, "ShadowQuality": 1,
            "PostProcessQuality": 2, "TextureQuality": 2, "EffectsQuality": 1,
            "FoliageQuality": 1, "ShadingQuality": 1,
        },
        "game_settings": {
            "MeshQuality": 2, "ScreenPercentage": 100,
            "SteamDeckScreenPercentage": 80, "SteamDeckEffectsQuality": 1,
            "SteamDeckShadowQuality": 1, "SteamDeckMeshQuality": 2,
            "SteamDeckTextureQuality": 2,
        },
        "system": {},
    },
}


# --------------------------------------------------------------------------- io

def log(msg: str) -> None:
    print(msg, flush=True)


def run(cmd: list[str], **kw) -> str:
    p = subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)
    if p.returncode != 0:
        tail = (p.stderr or p.stdout or "")[-2000:]
        raise RuntimeError(f"Command failed ({p.returncode}): {' '.join(map(str, cmd))}\n{tail}")
    return p.stdout


def seven_zip() -> str:
    for c in (r"C:\Program Files\7-Zip\7z.exe", r"C:\Program Files (x86)\7-Zip\7z.exe"):
        if Path(c).exists():
            return c
    exe = shutil.which("7z")
    if exe:
        return exe
    raise RuntimeError("7-Zip not found. Install it with: winget install 7zip.7zip")


def find_app(source: Path, progress=log) -> Path:
    source = source.expanduser().resolve()
    if source.is_dir() and source.suffix.lower() == ".app":
        return source
    if source.is_dir():
        hits = list(source.glob("*.app")) + list(source.rglob("Stray.app"))
        if hits:
            return hits[0]
        raise RuntimeError(f"No .app found under {source}")
    if source.is_file() and source.suffix.lower() == ".dmg":
        out = source.parent / f"{source.stem}_extracted"
        out.mkdir(parents=True, exist_ok=True)
        progress(f"Extracting DMG to {out} (this can take a few minutes)...")
        # The outer DMG holds an APFS image; extract it, then pull only Stray.app
        # (the volume also has an Applications symlink Windows cannot create).
        subprocess.run([seven_zip(), "x", str(source), f"-o{out}", "-y"],
                       capture_output=True, text=True)
        apfs = next(iter(out.glob("*.apfs")), None)
        if apfs:
            run([seven_zip(), "x", str(apfs), f"-o{out}", "-y", "Stray.app"])
        hits = list(out.rglob("Stray.app"))
        if hits:
            return hits[0]
        raise RuntimeError("Stray.app not found inside the DMG")
    raise RuntimeError("Pick Stray.app or the Stray .dmg file")


# ------------------------------------------------------------------- inspection

def macho_arch(path: Path) -> str:
    with open(path, "rb") as f:
        head = f.read(8)
    magic = struct.unpack("<I", head[:4])[0]
    if magic in (0xFEEDFACF, 0xFEEDFACE):
        cpu = struct.unpack("<I", head[4:8])[0]
    elif magic in (0xCAFEBABE, 0xBEBAFECA):
        return "fat"
    else:
        return "unknown"
    return {0x0100000C: "arm64", 0x00000007: "x86"}.get(cpu, hex(cpu))


def app_info(app: Path) -> dict:
    with open(app / "Contents" / "Info.plist", "rb") as f:
        return plistlib.load(f)


def find_paks(app: Path) -> list[Path]:
    direct = app / "Contents" / "UE4" / "Hk_project" / "Content" / "Paks"
    paks = sorted(direct.glob("*.pak"))
    if not paks:
        paks = sorted(app.rglob("*.pak"))
    return paks


def extract_icu(pak: Path, out_dir: Path) -> tuple[int, int]:
    try:
        import repak
    except ImportError:
        raise RuntimeError("repak is missing. Run: python -m pip install repak")
    root = out_dir / "StrayICU" / "icudt64l"
    reader = repak.PakBuilder().reader(str(pak))
    entries = sorted(e for e in reader.files() if e.startswith(ICU_PREFIX))
    manifest, total = [], 0
    for e in entries:
        rel = e[len(ICU_PREFIX):]
        dest = root / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        reader.read_file(e, str(dest))
        data = dest.read_bytes()
        total += len(data)
        manifest.append(f"{hashlib.sha256(data).hexdigest()}  {len(data):>9}  icudt64l/{rel}")
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "manifest_sha256.txt").write_text("\n".join(manifest) + "\n", encoding="utf-8")
    return len(entries), total


# ---------------------------------------------------------------------- configs

def apply_overrides(text: str, section: str, overrides: dict) -> str:
    """Replace keys in a section, append the rest at the end of that section."""
    out, pending, inside = [], dict(overrides), False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if inside:
                out.extend(f"{k}={v}" for k, v in pending.items())
                pending.clear()
            inside = stripped[1:-1] == section
            out.append(line)
            continue
        if inside and "=" in stripped and not stripped.startswith(";"):
            key = stripped.split("=", 1)[0].strip()
            if key in pending:
                out.append(f"{key}={pending.pop(key)}")
                continue
        out.append(line)
    if inside:
        out.extend(f"{k}={v}" for k, v in pending.items())
    return "\n".join(out) + "\n"


def set_kv(text: str, key: str, value) -> str:
    lines = text.splitlines()
    prefix = f"{key}="
    for i, line in enumerate(lines):
        if line.strip().startswith(prefix):
            lines[i] = f"{key}={value}"
    return "\n".join(lines) + "\n"


def render_configs(profile_key: str) -> tuple[str, str]:
    p = PROFILES[profile_key]
    engine = apply_overrides(ENGINE_BASE, "SystemSettings", p["system"])
    gus = GAME_USER_BASE
    rx, ry = p["resolution"]
    for k, v in (("ResolutionSizeX", rx), ("ResolutionSizeY", ry),
                 ("LastUserConfirmedResolutionSizeX", rx),
                 ("LastUserConfirmedResolutionSizeY", ry),
                 ("FrameRateLimit", f"{p['frame_rate']}.000000")):
        gus = set_kv(gus, k, v)
    gus = set_kv(gus, "sg.ResolutionQuality", f"{p['resolution_quality']}.000000")
    for k, v in p["scalability"].items():
        gus = set_kv(gus, f"sg.{k}", v)
    for k, v in p.get("game_settings", {}).items():
        gus = set_kv(gus, k, v)
    return engine, gus


# ----------------------------------------------------------------------- prepare

def prepare(source: Path, out: Path, bundle_id: str, profile_key: str,
            do_icu: bool = True, progress=log) -> dict:
    out = out.expanduser().resolve()
    out.mkdir(parents=True, exist_ok=True)

    progress("Locating Stray.app ...")
    app = find_app(source, progress)
    progress(f"Game: {app}")

    exe = app / "Contents" / "MacOS" / EXE_NAME
    if not exe.exists():
        raise RuntimeError(f"{EXE_NAME} not found - is this the Mac version of Stray?")
    arch = macho_arch(exe)
    if arch != "arm64":
        raise RuntimeError(f"Expected an arm64 Mac build, found '{arch}'. The iOS shims need arm64.")

    info = app_info(app)
    version = info.get("CFBundleShortVersionString", "?")
    build = info.get("CFBundleVersion", "?")
    paks = find_paks(app)
    if not paks:
        raise RuntimeError("No Unreal PAK files found in the app")
    progress(f"Stray {version} ({build}), {arch}, {len(paks)} PAK file(s)")

    icu_files = icu_bytes = 0
    if do_icu:
        progress("Extracting ICU data (this is the slow part) ...")
        icu_files, icu_bytes = extract_icu(paks[0], out / "icu")
        progress(f"ICU: {icu_files} files, {icu_bytes / 1e6:.2f} MB")

    progress("Writing configs ...")
    cfg = out / "configs"
    cfg.mkdir(exist_ok=True)
    engine, gus = render_configs(profile_key)
    (cfg / "Engine.ini").write_text(engine, encoding="utf-8")
    (cfg / "GameUserSettings.ini").write_text(gus, encoding="utf-8")

    manifest = {
        "launcher_version": LAUNCHER_VERSION,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "source_app": str(app),
        "game_version": version,
        "bundle_version": build,
        "arch": arch,
        "bundle_id": bundle_id,
        "profile": profile_key,
        "paks": [{"name": p.name, "size": p.stat().st_size} for p in paks],
        "icu": {"files": icu_files, "bytes": icu_bytes},
        "outputs": {
            "configs": str(cfg),
            "icu": str(out / "icu") if do_icu else None,
        },
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (out / "ci-commands.md").write_text(ci_notes(manifest), encoding="utf-8")
    progress(f"Done: {out}")
    return manifest


def ci_notes(m: dict) -> str:
    bundle = m["bundle_id"]
    return f"""# Stray iOS - CI notes

Generated by Stray Launcher {m['launcher_version']} on {m['generated']}
for **Stray {m['game_version']} ({m['bundle_version']})**, {m['arch']}, bundle id `{bundle}`.

> Never commit game files, PAKs, keys or IPAs to GitHub.

## On the macOS runner (GitHub Actions, `macos-14`)

```bash
# 1. Build the compatibility shims
./scripts/compile_shims.sh build/shims

# 2. Stage the shim directory (compiled dylibs + Info-ios.plist + entitlements.plist)
#    convert_app.py looks for Info-ios.plist and entitlements.plist next to the dylibs.

# 3. Convert the bundle (unsigned - Sideloadly signs on the Windows PC)
python3 scripts/convert_app.py \\
  --unsigned \\
  --shim-dir build/shims \\
  --working-dir "Contents/UE4/Hk_project/Binaries/Mac" \\
  --redirect "Internationalization=Documents/stray/StrayICU" \\
  "Stray.app" "out/Stray.app" "{bundle}"

# 4. Package the IPA
mkdir -p out/Payload
cp -R out/Stray.app out/Payload/
(cd out && zip -qry Stray-unsigned.ipa Payload)
```

## On the Windows PC

```powershell
# Sign and install with Sideloadly (free Apple ID is fine), then:
.\\ios-porting\\tools\\iphone\\launch.ps1 -Console
.\\ios-porting\\tools\\iphone\\push-config.ps1 -Local .\\configs\\Engine.ini -Remote 'stray/Engine.ini'
.\\ios-porting\\tools\\iphone\\pull-logs.ps1 -Remote 'log.txt'
```

## Inputs from this folder

- `configs/Engine.ini` - iPhone 13 profile `{m['profile']}`
- `configs/GameUserSettings.ini`
- `icu/StrayICU` - {m['icu']['files']} ICU files ({m['icu']['bytes'] / 1e6:.2f} MB)
- `manifest.json` - everything above, machine-readable
"""


# --------------------------------------------------------------------------- GUI

def run_gui() -> None:
    import tkinter as tk
    from tkinter import filedialog, messagebox, scrolledtext, ttk

    root = tk.Tk()
    root.title("Stray iOS Launcher")
    root.geometry("880x660")
    root.minsize(760, 560)

    source_var = tk.StringVar()
    out_var = tk.StringVar(value=str(DEFAULT_OUT))
    bundle_var = tk.StringVar(value=DEFAULT_BUNDLE_ID)
    profile_var = tk.StringVar(value=PROFILES["iphone13-safe"]["label"])
    ipa_var = tk.StringVar()
    log_q: queue.Queue = queue.Queue()

    frame = ttk.Frame(root, padding=12)
    frame.pack(fill="both", expand=True)

    ttk.Label(frame, text="Stray iOS Launcher", font=("Segoe UI", 16, "bold")).grid(
        row=0, column=0, columnspan=3, sticky="w", pady=(0, 8))

    ttk.Label(frame, text="Game files (.app or .dmg)").grid(row=1, column=0, sticky="w")
    ttk.Entry(frame, textvariable=source_var).grid(row=2, column=0, columnspan=2, sticky="ew", pady=2)
    ttk.Button(frame, text="File...", command=lambda: source_var.set(
        filedialog.askopenfilename(filetypes=[("Stray installer", "*.dmg"), ("All files", "*.*")])
        or source_var.get())).grid(row=2, column=2, sticky="ew", padx=(4, 0))
    ttk.Button(frame, text="Folder...", command=lambda: source_var.set(
        filedialog.askdirectory() or source_var.get())).grid(row=3, column=2, sticky="ew", padx=(4, 0))

    ttk.Label(frame, text="Output folder").grid(row=4, column=0, sticky="w", pady=(8, 0))
    ttk.Entry(frame, textvariable=out_var).grid(row=5, column=0, columnspan=2, sticky="ew", pady=2)
    ttk.Button(frame, text="Folder...", command=lambda: out_var.set(
        filedialog.askdirectory() or out_var.get())).grid(row=5, column=2, sticky="ew", padx=(4, 0))

    opts = ttk.Frame(frame)
    opts.grid(row=6, column=0, columnspan=3, sticky="ew", pady=(8, 0))
    ttk.Label(opts, text="Profile").pack(side="left")
    profile_box = ttk.Combobox(opts, textvariable=profile_var, state="readonly", width=38,
                               values=[p["label"] for p in PROFILES.values()])
    profile_box.pack(side="left", padx=(6, 16))
    ttk.Label(opts, text="Bundle ID").pack(side="left")
    ttk.Entry(opts, textvariable=bundle_var, width=24).pack(side="left", padx=(6, 0))

    prepare_btn = ttk.Button(frame, text="Prepare game files")
    prepare_btn.grid(row=7, column=0, sticky="ew", pady=10)
    open_btn = ttk.Button(frame, text="Open output", state="disabled",
                         command=lambda: os.startfile(out_var.get()))
    open_btn.grid(row=7, column=1, sticky="ew", pady=10, padx=4)
    copy_btn = ttk.Button(frame, text="Copy CI command", state="disabled",
                         command=lambda: (root.clipboard_clear(),
                                          root.clipboard_append(f"cat {Path(out_var.get()) / 'ci-commands.md'}"),
                                          messagebox.showinfo("Copied", "CI command copied.")))
    copy_btn.grid(row=7, column=2, sticky="ew", pady=10)

    log_box = scrolledtext.ScrolledText(frame, height=16, wrap="word")
    log_box.grid(row=8, column=0, columnspan=3, sticky="nsew")
    frame.rowconfigure(8, weight=1)
    frame.columnconfigure(0, weight=1)

    install = ttk.LabelFrame(frame, text="Install (needs a signed IPA from Sideloadly)", padding=8)
    install.grid(row=9, column=0, columnspan=3, sticky="ew", pady=(10, 0))
    ttk.Entry(install, textvariable=ipa_var).pack(side="left", fill="x", expand=True)
    ttk.Button(install, text="IPA...", command=lambda: ipa_var.set(
        filedialog.askopenfilename(filetypes=[("iOS app", "*.ipa")]) or ipa_var.get())).pack(side="left", padx=4)
    ttk.Button(install, text="Install to iPhone", command=lambda: install_ipa(ipa_var.get())).pack(side="left")

    def write(msg: str) -> None:
        log_box.insert("end", msg + "\n")
        log_box.see("end")

    def poll() -> None:
        try:
            while True:
                kind, payload = log_q.get_nowait()
                if kind == "log":
                    write(payload)
                elif kind == "done":
                    prepare_btn.config(state="normal")
                    open_btn.config(state="normal")
                    copy_btn.config(state="normal")
                    write(json.dumps(payload, indent=2))
                    messagebox.showinfo("Prepared", "Game files prepared.\nSee ci-commands.md for the build steps.")
                elif kind == "error":
                    prepare_btn.config(state="normal")
                    write("ERROR: " + payload)
                    messagebox.showerror("Failed", payload)
        except queue.Empty:
            pass
        if prepare_btn.cget("state") == "disabled":
            root.after(150, poll)

    def start() -> None:
        source = source_var.get().strip()
        if not source:
            messagebox.showwarning("Missing", "Pick your Stray .app or .dmg first.")
            return
        profile = next(k for k, v in PROFILES.items() if v["label"] == profile_var.get())
        prepare_btn.config(state="disabled")
        log_box.delete("1.0", "end")

        def worker() -> None:
            try:
                m = prepare(Path(source), Path(out_var.get()), bundle_var.get().strip() or DEFAULT_BUNDLE_ID,
                            profile, progress=lambda s: log_q.put(("log", s)))
                log_q.put(("done", m))
            except Exception as e:  # noqa: BLE001 - show any failure in the UI
                log_q.put(("error", str(e)))

        threading.Thread(target=worker, daemon=True).start()
        root.after(150, poll)

    def install_ipa(path: str) -> None:
        if not path or not Path(path).exists():
            messagebox.showwarning("Missing", "Pick a signed .ipa first.")
            return

        def worker() -> None:
            try:
                run([sys.executable, "-m", "pymobiledevice3", "apps", "install", path])
                log_q.put(("log", f"Installed {path}"))
            except Exception as e:  # noqa: BLE001
                log_q.put(("error", str(e)))

        threading.Thread(target=worker, daemon=True).start()
        root.after(150, poll)

    prepare_btn.config(command=start)
    write("1) Pick your Stray .app or .dmg  2) Choose a profile  3) Prepare")
    write(f"Profiles: {', '.join(PROFILES)}")
    root.mainloop()


# --------------------------------------------------------------------------- CLI

def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Prepare Stray Mac game files for an iOS build")
    ap.add_argument("--prepare", action="store_true", help="run preparation without the GUI")
    ap.add_argument("--check", action="store_true", help="validate the game files only")
    ap.add_argument("--source", help="Stray.app or Stray .dmg")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help=f"output folder (default: {DEFAULT_OUT})")
    ap.add_argument("--bundle-id", default=DEFAULT_BUNDLE_ID)
    ap.add_argument("--profile", choices=list(PROFILES), default="iphone13-safe")
    ap.add_argument("--skip-icu", action="store_true", help="do not extract the ICU tree")
    a = ap.parse_args(argv)

    if a.prepare or a.check:
        if not a.source:
            ap.error("--source is required with --prepare/--check")
        try:
            m = prepare(Path(a.source), Path(a.out), a.bundle_id, a.profile,
                        do_icu=not (a.skip_icu or a.check))
        except Exception as e:  # noqa: BLE001
            print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print(json.dumps(m, indent=2))
        return 0

    run_gui()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
