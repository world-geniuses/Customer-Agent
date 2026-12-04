"""从 DSH shop-accounts 插件导入店铺与账号。

数据来源：`~/.dsh/shop-accounts/accounts.json`（可用 DSH_SHOP_ACCOUNTS_DIR 覆盖）。
登录态：插件把登录会话留在 ego lite 的 profile 里，这里用无窗口实例 + CDP 读出
cookie，再交给各渠道的登录模块解析店铺身份，避免用户重复登录。
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from service.account_service import account_service
from utils.logger_loguru import get_logger

logger = get_logger("DshImport")

PLATFORM_CHANNELS = {"pdd": "pinduoduo", "douyin": "douyin", "taobao": "taobao"}
CHANNEL_LABELS = {"pinduoduo": "拼多多", "douyin": "抖音", "taobao": "淘宝"}
# 各平台登录 cookie 所在域；读 cookie 时按域过滤，避免把无关站点的会话带进库里
COOKIE_DOMAINS = {
    "pdd": ("pinduoduo.com",),
    "douyin": ("douyin.com", "iesdouyin.com"),
    "taobao": ("taobao.com", "tmall.com"),
}
SUPPORTED_CHANNELS = ("pinduoduo", "douyin")


class DshImportError(RuntimeError):
    """导入前置条件不满足（插件目录缺失、ego 未安装等）。"""


class ImportSkip(Exception):
    """单个账号无法导入，但不影响其余账号。"""


@dataclass
class DshAccount:
    plugin_id: str
    platform: str
    name: str
    login_name: str
    account_type: str
    ego_profile: str
    ego_space: str
    logged_in: bool

    @property
    def channel(self) -> str:
        return PLATFORM_CHANNELS.get(self.platform, self.platform)

    @property
    def label(self) -> str:
        return f"{CHANNEL_LABELS.get(self.channel, self.platform)}/{self.name}"


@dataclass
class ImportNode:
    """一个店铺（插件账号）的导入结果，供界面按节点展示。"""

    label: str
    status: str  # success | skipped | failed
    title: str = ""
    detail: str = ""


@dataclass
class DshImportOutcome:
    nodes: List[ImportNode] = field(default_factory=list)
    shops: int = 0
    accounts: int = 0

    @property
    def changed(self) -> bool:
        return bool(self.shops or self.accounts)

    def count(self, status: str) -> int:
        return sum(1 for node in self.nodes if node.status == status)

    def summary_line(self) -> str:
        parts = [f"新增店铺 {self.shops} 个", f"新增账号 {self.accounts} 个"]
        skipped = self.count("skipped")
        failed = self.count("failed")
        if skipped:
            parts.append(f"跳过 {skipped} 个")
        if failed:
            parts.append(f"失败 {failed} 个")
        return "，".join(parts)

    def summary_lines(self) -> List[str]:
        lines = [self.summary_line()]
        lines.extend(f"  · {node.label}：{node.detail or node.title}" for node in self.nodes)
        return lines


def default_data_dir() -> Path:
    override = os.environ.get("DSH_SHOP_ACCOUNTS_DIR", "").strip()
    if override:
        return Path(override)
    return Path(os.path.expanduser("~")) / ".dsh" / "shop-accounts"


def find_ego_app() -> Optional[str]:
    override = os.environ.get("EGOLITE_APP", "").strip()
    if override and Path(override).is_file():
        return override
    candidates = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files"))
        / "Citro Labs" / "ego lite" / "Application" / "ego.exe",
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Programs" / "ego lite" / "Application" / "ego.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def find_ego_user_data() -> Optional[str]:
    override = os.environ.get("EGOLITE_USER_DATA", "").strip()
    if override and Path(override).is_dir():
        return override
    candidate = (
        Path(os.environ.get("LOCALAPPDATA", ""))
        / "Citro Labs" / "ego lite" / "User Data"
    )
    return str(candidate) if candidate.is_dir() else None


def ego_running() -> bool:
    """ego lite 是否在运行；运行中 profile 被占用，无法另起实例读 cookie。"""
    if os.name != "nt":
        return False
    try:
        result = subprocess.run(
            ["tasklist", "/FI", "IMAGENAME eq ego.exe", "/NH"],
            capture_output=True, text=True, timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return "ego.exe" in (result.stdout or "").lower()


def load_accounts(data_dir: Optional[Path] = None) -> List[DshAccount]:
    root = Path(data_dir) if data_dir else default_data_dir()
    accounts_file = root / "accounts.json"
    if not accounts_file.is_file():
        raise DshImportError(f"未找到 DSH 店铺数据：{accounts_file}")
    try:
        payload = json.loads(accounts_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise DshImportError(f"读取 DSH 店铺数据失败：{type(exc).__name__}") from exc

    accounts: List[DshAccount] = []
    for item in payload.get("accounts") or []:
        if not isinstance(item, dict):
            continue
        platform = str(item.get("platform") or "").strip().lower()
        name = str(item.get("name") or "").strip()
        if not platform or not name:
            continue
        accounts.append(DshAccount(
            plugin_id=str(item.get("id") or ""),
            platform=platform,
            name=name,
            login_name=str(item.get("loginName") or name).strip(),
            account_type=str(item.get("accountType") or "seller").strip().lower(),
            ego_profile=str(item.get("egoProfile") or "").strip(),
            ego_space=str(item.get("egoSpace") or "").strip(),
            logged_in=bool((item.get("lastCheck") or {}).get("loggedIn")),
        ))
    return accounts


def _free_port(start: int = 9333) -> int:
    for port in range(start, start + 60):
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) != 0:
                return port
    raise DshImportError("找不到可用的调试端口")


def _wait_cdp(port: int, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{port}/json/version", timeout=2
            ) as response:
                json.loads(response.read())
                return True
        except Exception:
            time.sleep(0.4)
    return False


def _kill_tree(process: subprocess.Popen) -> None:
    try:
        process.terminate()
    except OSError:
        pass
    time.sleep(0.5)
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(process.pid)],
            capture_output=True,
        )
    else:
        try:
            process.kill()
        except OSError:
            pass


def read_profile_cookies(
    profile: str,
    domains: Iterable[str],
    timeout: float = 30.0,
) -> Dict[str, str]:
    """起一个无窗口 ego 实例读指定 profile 的 cookie（按域过滤）。"""
    ego = find_ego_app()
    user_data = find_ego_user_data()
    if not ego or not user_data:
        raise DshImportError("未找到 ego lite（无法读取插件登录态）")

    port = _free_port()
    process = subprocess.Popen(
        [
            ego, "--headless=new", "--disable-gpu",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={user_data}",
            f"--profile-directory={profile}",
            "--no-first-run", "--no-default-browser-check",
        ],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        if not _wait_cdp(port, timeout):
            raise DshImportError("ego 无窗口实例未能启动（profile 可能被占用）")
        from playwright.sync_api import sync_playwright

        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            try:
                cookies = browser.contexts[0].cookies() if browser.contexts else []
            finally:
                browser.close()
    finally:
        _kill_tree(process)

    wanted = tuple(domains)
    return {
        cookie["name"]: cookie["value"]
        for cookie in cookies
        if any(domain in cookie["domain"] for domain in wanted)
    }


class DshShopImporter:
    """把 DSH 插件里的店铺账号落库；已存在的店铺/账号直接跳过。"""

    def __init__(
        self,
        data_dir: Optional[Path] = None,
        cookie_reader: Optional[Callable[[str, Iterable[str]], Dict[str, str]]] = None,
    ):
        self.data_dir = Path(data_dir) if data_dir else default_data_dir()
        self._cookie_reader = cookie_reader or read_profile_cookies
        self._cookie_cache: Dict[str, Dict[str, str]] = {}
        self._profiles_scanned = False
        self._profile_names: List[str] = []

    # ---- cookie ----
    def _cookies_for(self, account: DshAccount) -> Dict[str, str]:
        domains = COOKIE_DOMAINS.get(account.platform, ())
        if not domains:
            return {}
        if account.ego_profile:
            found = self._read_profile(account.ego_profile, domains)
            if found:
                return found
        # 插件记录的 profile 可能已过期（实测 pdd 账号标 Profile 1，实际在 Profile 3）
        for profile in self._all_profiles():
            if profile == account.ego_profile:
                continue
            found = self._read_profile(profile, domains)
            if found:
                return found
        return {}

    def _read_profile(self, profile: str, domains: Iterable[str]) -> Dict[str, str]:
        key = f"{profile}|{','.join(domains)}"
        if key not in self._cookie_cache:
            self._cookie_cache[key] = self._cookie_reader(profile, domains) or {}
        return self._cookie_cache[key]

    def _all_profiles(self) -> List[str]:
        if self._profiles_scanned:
            return self._profile_names
        self._profiles_scanned = True
        user_data = find_ego_user_data()
        names: List[str] = []
        if user_data:
            names = sorted(
                item.name for item in Path(user_data).iterdir()
                if item.is_dir() and item.name.startswith("Profile")
            )
        self._profile_names = names
        return names

    # ---- 身份解析 ----
    def _resolve(self, account: DshAccount, cookies: Dict[str, str]):
        """返回 (shop_id, shop_name, shop_logo, user_id, username, status)。"""
        if account.channel == "pinduoduo":
            if not cookies:
                raise ImportSkip("插件里没有拼多多登录态")
            from Channel.pinduoduo.utils.API.get_shop_info import GetShopInfo
            from Channel.pinduoduo.utils.API.get_user_info import GetUserInfo

            info = GetShopInfo(cookies=cookies).get_shop_info()
            if not info:
                raise ImportSkip("用插件登录态查询店铺信息失败（可能已过期）")
            shop_id, shop_name, logo = info
            user = GetUserInfo(cookies=cookies).get_user_info()
            if user:
                user_id, username = str(user[0]), str(user[1] or account.login_name)
            else:
                user_id, username = account.plugin_id, account.login_name
            return str(shop_id), shop_name or account.name, logo or "", user_id, username, 1

        if account.channel == "douyin":
            from Channel.douyin.douyin_login import DouyinLogin

            shop_id = DouyinLogin._local_id(account.name, "shop")
            user_id = DouyinLogin._local_id(account.login_name, "user")
            # 抖音自动回复依赖登录时抓到的 pigeon 会话，仅 cookie 不够，需在机器人里重新验证
            return shop_id, account.name, "", user_id, account.login_name, None

        # 淘宝等机器人暂不支持的渠道：建占位条目，便于统一查看
        return account.plugin_id, account.name, "", account.plugin_id, account.login_name, None

    # ---- 落库 ----
    def _shop_exists(self, channel: str, shop_id: str) -> bool:
        return account_service.get_shop(channel, shop_id) is not None

    def _import_one(self, account: DshAccount, outcome: DshImportOutcome) -> ImportNode:
        cookies = self._cookies_for(account)
        shop_id, shop_name, logo, user_id, username, status = self._resolve(account, cookies)
        channel = account.channel

        if account_service.get_account(channel, shop_id, user_id):
            return ImportNode(account.label, "skipped", detail="账号已存在")

        created_shop = False
        if not self._shop_exists(channel, shop_id):
            account_service.add_shop(channel, shop_id, shop_name, logo)
            created_shop = True
            outcome.shops += 1

        if not account_service.add_account(
            channel, shop_id, user_id, username, "",
            json.dumps(cookies, ensure_ascii=False) if cookies else None,
        ):
            return ImportNode(account.label, "failed", detail="账号写入失败")

        if status is not None:
            account_service.update_account_status(channel, shop_id, user_id, status)
        outcome.accounts += 1
        return ImportNode(
            account.label,
            "success",
            title=f"{shop_name}({shop_id})",
            detail=f"账号 {username}({user_id})" + ("，新建店铺" if created_shop else ""),
        )

    def run(
        self,
        progress: Optional[Callable[[str], None]] = None,
        on_event: Optional[Callable[[str, object], None]] = None,
    ) -> DshImportOutcome:
        """执行导入。

        on_event("start", 店铺标签) 在开始处理某个店铺时触发；
        on_event("node", ImportNode) 在该店铺出结果时触发，供界面逐个显示节点。
        """
        notify = progress or (lambda _message: None)
        emit = on_event or (lambda _kind, _payload: None)
        accounts = load_accounts(self.data_dir)
        outcome = DshImportOutcome()
        if not accounts:
            return outcome

        if ego_running():
            raise DshImportError(
                "ego lite 正在运行，无法读取插件的登录态；请先关闭 ego lite 再导入"
            )

        for account in accounts:
            if account.account_type != "seller":
                node = ImportNode(account.label, "skipped", detail="买家账号不导入")
                outcome.nodes.append(node)
                emit("node", node)
                continue
            if account.channel not in PLATFORM_CHANNELS.values():
                node = ImportNode(account.label, "skipped", detail="不支持的平台")
                outcome.nodes.append(node)
                emit("node", node)
                continue

            notify(f"正在导入 {account.label} …")
            emit("start", account.label)
            try:
                node = self._import_one(account, outcome)
            except ImportSkip as exc:
                node = ImportNode(account.label, "skipped", detail=str(exc))
            except DshImportError:
                raise
            except Exception as exc:
                logger.error(f"DSH 导入失败: error_type={type(exc).__name__}")
                node = ImportNode(account.label, "failed", detail=type(exc).__name__)
            outcome.nodes.append(node)
            emit("node", node)

        notify("导入完成")
        return outcome
