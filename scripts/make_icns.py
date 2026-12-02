#!/usr/bin/env python3
"""Generate icon/icon.icns from the existing application icon.

The repository stores a 380x380 PNG named icon.ico (used as the Windows icon
source). macOS needs an .icns bundle; this script builds one with the system
sips/iconutil tools. Upscaling beyond 380px is unavoidable with the current
asset, but keeps the local .app build self-contained.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SIZES = (16, 32, 128, 256, 512)


def main() -> int:
    if sys.platform != "darwin":
        print("make_icns.py 只能在 macOS 上运行")
        return 1
    if not shutil.which("sips") or not shutil.which("iconutil"):
        print("缺少 sips 或 iconutil（macOS 系统工具）")
        return 1

    root = Path(__file__).resolve().parents[1]
    source = root / "icon" / "icon.ico"
    output = root / "icon" / "icon.icns"
    if not source.exists():
        print(f"找不到图标源文件: {source}")
        return 1

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        base = tmp_path / "base.png"
        subprocess.check_call(
            ["sips", "-s", "format", "png", str(source), "--out", str(base)],
            stdout=subprocess.DEVNULL,
        )
        iconset = tmp_path / "AgentCustomer.iconset"
        iconset.mkdir()
        for size in SIZES:
            subprocess.check_call(
                ["sips", "-z", str(size), str(size), str(base),
                 "--out", str(iconset / f"icon_{size}x{size}.png")],
                stdout=subprocess.DEVNULL,
            )
            retina = size * 2
            subprocess.check_call(
                ["sips", "-z", str(retina), str(retina), str(base),
                 "--out", str(iconset / f"icon_{size}x{size}@2x.png")],
                stdout=subprocess.DEVNULL,
            )
        subprocess.check_call(
            ["iconutil", "-c", "icns", str(iconset), "-o", str(output)]
        )
    print(f"已生成: {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
