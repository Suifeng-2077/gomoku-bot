"""Download and install the official Rapfi engine release (Windows).

Rapfi is not bundled in this repository (it is ~35 MB and GPL-3.0).  This
script downloads the official ``Rapfi-engine.7z`` asset from GitHub, verifies
its SHA-256, extracts it under ``engines/rapfi`` and selects the best Windows
build for this CPU (AVXVNNI -> AVX2 -> SSE) as ``pbrain-rapfi.exe``.

Usage:
    python scripts/setup_engine.py
    python scripts/setup_engine.py --mirror https://ghproxy.net/

Requires: Python 3.10+, ``py7zr`` (in requirements.txt), internet access.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET_DIR = ROOT / "engines" / "rapfi"
RELEASE_TAG = "250615"
ASSET_NAME = "Rapfi-engine.7z"
OFFICIAL_URL = f"https://github.com/dotb1ue/rapfi/releases/download/{RELEASE_TAG}/{ASSET_NAME}"
EXPECTED_SIZE = 36_786_619
EXPECTED_SHA256 = "1a3e24024062a153ac079060ee9589a37c6bdd1ecc54fed3908793c519594e05"
WINDOWS_BUILDS = (
    "pbrain-rapfi-windows-avxvnni.exe",
    "pbrain-rapfi-windows-avx2.exe",
    "pbrain-rapfi-windows-sse.exe",
)


def _download(url: str, dest: Path) -> None:
    print(f"[setup] downloading {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "gomoku-bot-setup/0.1"})
    with urllib.request.urlopen(req, timeout=120) as resp, dest.open("wb") as fh:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = resp.read(1024 * 256)
            if not chunk:
                break
            fh.write(chunk)
            done += len(chunk)
            if total and done % (1024 * 1024 * 4) < 1024 * 256:
                print(f"  {done / 1048576:.1f} / {total / 1048576:.1f} MB")
    print(f"[setup] downloaded {dest.stat().st_size} bytes")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _select_windows_exe(target_dir: Path) -> Path:
    for name in WINDOWS_BUILDS:
        candidate = target_dir / name
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(f"no Windows pbrain-rapfi executable found in {target_dir}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Download and install Rapfi engine (official release 250615)")
    ap.add_argument("--mirror", default="", help="optional mirror prefix, e.g. https://ghproxy.net/")
    ap.add_argument("--force", action="store_true", help="re-download even if engines/rapfi/pbrain-rapfi.exe exists")
    args = ap.parse_args(argv)

    if sys.platform != "win32":
        print("[setup] note: this installer selects a Windows build; Linux/macOS users can extract the archive manually and pick a matching pbrain-rapfi-* binary.")
    target = TARGET_DIR
    default_exe = target / "pbrain-rapfi.exe"
    if default_exe.is_file() and not args.force:
        print(f"[setup] already installed: {default_exe}")
        return 0

    try:
        import py7zr  # type: ignore
    except ImportError:
        print("[setup] missing py7zr; run: python -m pip install -r requirements.txt", file=sys.stderr)
        return 2

    target.mkdir(parents=True, exist_ok=True)
    archive = target / ASSET_NAME
    if archive.is_file() and archive.stat().st_size == EXPECTED_SIZE:
        print(f"[setup] using existing archive {archive}")
    else:
        urls = [OFFICIAL_URL]
        if args.mirror:
            urls.insert(0, args.mirror.rstrip("/") + "/" + OFFICIAL_URL)
        # Fall back to the public ghproxy mirror if direct GitHub is blocked.
        urls.append("https://ghproxy.net/" + OFFICIAL_URL)
        last_exc = None
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td) / ASSET_NAME
            for url in urls:
                try:
                    _download(url, tmp)
                    if tmp.stat().st_size != EXPECTED_SIZE:
                        raise RuntimeError(f"unexpected size {tmp.stat().st_size}, expected {EXPECTED_SIZE}")
                    shutil.move(str(tmp), str(archive))
                    last_exc = None
                    break
                except Exception as exc:  # try next source
                    last_exc = exc
                    print(f"[setup] source failed: {url}: {exc}")
            if last_exc is not None:
                print("[setup] all download sources failed", file=sys.stderr)
                return 1

    digest = _sha256(archive)
    if digest.lower() != EXPECTED_SHA256:
        print(f"[setup] SHA-256 mismatch: got {digest}, expected {EXPECTED_SHA256}", file=sys.stderr)
        return 1
    print(f"[setup] SHA-256 OK: {digest}")

    print(f"[setup] extracting to {target}")
    with py7zr.SevenZipFile(archive, mode="r") as z:
        z.extractall(path=target)

    exe = _select_windows_exe(target)
    shutil.copy2(exe, default_exe)
    print(f"[setup] installed: {default_exe} (from {exe.name})")
    print("[setup] done. Run: python -m gomoku_bot.gui")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
