#!/usr/bin/env python3
"""Build an unsigned macOS .app for local use.

This is the macOS counterpart of scripts/build_win_exe.py. It produces a
PyInstaller BUNDLE (dist/Agent-Customer.app) and ad-hoc signs it so the app can
be launched on the build machine. It does NOT notarize or produce a .dmg; those
belong to the release pipeline and require an Apple Developer ID.
"""
from __future__ import annotations

import argparse
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


APP_NAME = "Agent-Customer"
APP_BUNDLE = f"{APP_NAME}.app"
APP_EXECUTABLE = "AgentCustomer"


def run(cmd, **kwargs):
    print(f"执行: {' '.join(str(c) for c in cmd)}")
    subprocess.check_call([str(c) for c in cmd], **kwargs)


def ensure_uv() -> str:
    uv = shutil.which("uv")
    if uv:
        return uv
    user_uv = Path.home() / ".local" / "bin" / "uv"
    if user_uv.exists():
        return str(user_uv)
    raise RuntimeError(
        "未检测到 uv，请先安装：\n"
        "  curl -LsSf https://astral.sh/uv/install.sh | sh\n"
        "或参考 https://docs.astral.sh/uv/getting-started/installation/"
    )


def check_platform() -> None:
    if sys.platform != "darwin":
        raise RuntimeError(
            f"当前平台: {platform.system()}\n"
            "macOS .app 必须在 macOS 上构建。"
        )


def read_code_version() -> str:
    """Read utils/version.py without importing the whole utils package."""
    version_file = Path(__file__).resolve().parents[1] / "utils" / "version.py"
    namespace: dict = {}
    try:
        exec(version_file.read_text(encoding="utf-8"), namespace)
        return str(namespace.get("__version__") or "").strip()
    except (OSError, SyntaxError):
        return ""


def get_version() -> str:
    env = os.environ.get("APP_VERSION", "").strip().lstrip("v")
    if env:
        return env
    return read_code_version() or "0.0.0-dev"


def build_app(clean: bool) -> Path:
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)

    uv = ensure_uv()
    venv_path = (root / ".venv").resolve()
    if not venv_path.exists():
        run([uv, "venv", "--python", "3.11"])

    run([uv, "sync"])
    run([uv, "pip", "install", "pyinstaller"])

    if clean:
        for name in ("dist", "build"):
            path = root / name
            if path.exists():
                shutil.rmtree(path)
                print(f"已清理: {name}/")

    icon = root / "icon" / "icon.icns"
    if not icon.exists():
        print("未找到 icon/icon.icns，先生成...")
        run([sys.executable, "scripts/make_icns.py"])
        if not icon.exists():
            raise FileNotFoundError("生成 icon/icon.icns 失败")

    pyinstaller = venv_path / "bin" / "pyinstaller"
    if not pyinstaller.exists():
        pyinstaller = Path("pyinstaller")

    version = get_version()
    if version:
        os.environ["APP_VERSION"] = version
        print(f"应用版本号: {version}")

    run([
        str(pyinstaller),
        "--noconfirm",
        "--distpath", "dist",
        "--workpath", "build",
        "--clean",
        "scripts/agent_customer.spec",
    ])

    app_path = root / "dist" / APP_BUNDLE
    executable = app_path / "Contents" / "MacOS" / APP_EXECUTABLE
    if not executable.exists():
        raise RuntimeError(f"构建失败，找不到 {executable}")
    return app_path


def adhoc_sign(app_path: Path) -> None:
    codesign = shutil.which("codesign")
    if not codesign:
        print("未找到 codesign，跳过 ad-hoc 签名")
        return
    run([codesign, "--force", "--deep", "--sign", "-", str(app_path)])
    run([codesign, "--verify", "--deep", "--strict", str(app_path)])


def make_zip(app_path: Path, version: str) -> Path:
    archive = app_path.parent / (
        f"{APP_NAME}-macOS-{version}.zip" if version else f"{APP_NAME}-macOS.zip"
    )
    run([
        "ditto", "-c", "-k", "--keepParent", str(app_path), str(archive)
    ])
    return archive


def main() -> None:
    parser = argparse.ArgumentParser(description="构建 macOS 未签名 .app")
    parser.add_argument("--clean", action="store_true", help="构建前清理 dist/build")
    parser.add_argument("--no-sign", action="store_true", help="跳过 ad-hoc 签名")
    parser.add_argument("--skip-zip", action="store_true", help="不生成 zip")
    args = parser.parse_args()

    check_platform()
    app_path = build_app(clean=args.clean)

    if not args.no_sign:
        adhoc_sign(app_path)

    version = os.environ.get("APP_VERSION", "")
    archive = None if args.skip_zip else make_zip(app_path, version)

    print("\n" + "=" * 55)
    print(f"构建完成: {app_path}")
    if archive:
        print(f"压缩包:   {archive}")
    print("=" * 55)
    print("启动: open dist/Agent-Customer.app")
    print("未签名/未公证：首次打开若被 Gatekeeper 拦截，请右键 → 打开；")
    print("或执行: xattr -dr com.apple.quarantine dist/Agent-Customer.app")


if __name__ == "__main__":
    main()
