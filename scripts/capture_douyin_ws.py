#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""抓取抖音飞鸽 pigeon 模板（带逐帧诊断）。

产物（temp/）：
  - dy_ws_raw.json          所有 WS 帧（含主机、命令号），用于分析
  - dy_http_raw.json        所有 jinritemai POST 请求体
  - dy_send_capture.json    抓到必需命令帧后生成
  - dy_usermsg_template.json get_user_message 请求体
"""
from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

WORKSPACE_URL = "https://im.jinritemai.com/pc_seller_v2/main/workspace"
PROFILE_DIR = ROOT / "tools" / "reverse_probe" / "douyin" / "profile_v2"
TEMP_DIR = ROOT / "temp"

REQUIRED_COMMANDS = {10008: "握手", 10011: "注册", 10013: "打开会话", 10018: "发送文本"}


def find_edge():
    from utils.platform_runtime import find_local_browser

    path, _ = find_local_browser(("msedge", "chrome"))
    return path


def cmd_of(raw: bytes):
    try:
        from tools.reverse_probe.douyin.pigeon_transport import _cmd_of

        return _cmd_of(raw)
    except Exception:
        return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--timeout", type=int, default=900)
    args = parser.parse_args()

    edge = find_edge()
    if not edge:
        print("未找到 Edge/Chrome")
        return 1
    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    TEMP_DIR.mkdir(parents=True, exist_ok=True)

    from playwright.sync_api import sync_playwright

    frames = []
    ws_urls = {}
    http_posts = []

    try:
        with sync_playwright() as p:
            context = p.chromium.launch_persistent_context(
                str(PROFILE_DIR), executable_path=edge, headless=False,
                args=["--disable-blink-features=AutomationControlled"],
            )
            page = context.pages[0] if context.pages else context.new_page()
            cdp = context.new_cdp_session(page)
            cdp.send("Network.enable")

            def on_created(e):
                ws_urls[e.get("requestId", "")] = e.get("url", "")
                print(f"  [WS] {e.get('url', '')[:110]}")

            def on_frame(e):
                rid = e.get("requestId", "")
                url = ws_urls.get(rid, "")
                resp = e.get("response") or {}
                if resp.get("opcode") != 2:
                    return
                try:
                    raw = base64.b64decode(resp.get("payloadData") or "")
                except Exception:
                    return
                command = cmd_of(raw)
                host = url.split("/")[2] if "//" in url else url
                frames.append({"host": host, "cmd": command, "size": len(raw),
                               "b64": base64.b64encode(raw).decode()})
                print(f"  [帧] {host} cmd={command} {len(raw)}B")

            def on_request(e):
                req = e.get("request") or {}
                url = req.get("url", "")
                if "jinritemai" not in url:
                    return
                post = req.get("postData")
                if post:
                    http_posts.append({"url": url.split("?")[0], "body": post[:200000]})
                    print(f"  [HTTP POST] {url.split('?')[0]}")

            cdp.on("Network.webSocketCreated", on_created)
            cdp.on("Network.webSocketFrameSent", on_frame)
            cdp.on("Network.requestWillBeSent", on_request)

            page.goto(WORKSPACE_URL, wait_until="domcontentloaded", timeout=120000)
            print("\n请点开买家会话并发送一条消息；抓到 10013/10018 会自动结束。\n")

            deadline = time.time() + args.timeout
            last_save = 0.0
            while time.time() < deadline:
                page.wait_for_timeout(1000)
                if time.time() - last_save > 3:
                    last_save = time.time()
                    (TEMP_DIR / "dy_ws_raw.json").write_text(
                        json.dumps(frames, ensure_ascii=False, indent=1), encoding="utf-8"
                    )
                commands = {f["cmd"] for f in frames}
                if set(REQUIRED_COMMANDS).issubset(commands):
                    print("\n已捕获全部必需帧，保存…")
                    break
                if not context.pages:
                    print("\n浏览器已关闭，保存…")
                    break
    except Exception as exc:
        print(f"\n抓包中断（{type(exc).__name__}），保存…")

    raw_path = TEMP_DIR / "dy_ws_raw.json"
    raw_path.write_text(json.dumps(frames, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已保存原始 WS 帧: {raw_path}（{len(frames)} 帧）")

    if http_posts:
        http_path = TEMP_DIR / "dy_http_raw.json"
        http_path.write_text(json.dumps(http_posts, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"已保存 HTTP 请求: {http_path}（{len(http_posts)} 条）")

    commands = sorted({f["cmd"] for f in frames if f["cmd"] is not None})
    print(f"捕获到的命令号: {commands}")

    missing = [f"{cmd}({name})" for cmd, name in REQUIRED_COMMANDS.items() if cmd not in commands]
    if missing:
        print(f"缺少: {', '.join(missing)}")
        return 2

    ws_path = TEMP_DIR / "dy_send_capture.json"
    ws_path.write_text(
        json.dumps(
            {"captured_at": time.strftime("%Y-%m-%d %H:%M:%S"),
             "ws_sent": [{"b64": f["b64"]} for f in frames if f["host"] == "ws.fxg.jinritemai.com"]},
            ensure_ascii=False, indent=1,
        ),
        encoding="utf-8",
    )
    print(f"已生成模板: {ws_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
