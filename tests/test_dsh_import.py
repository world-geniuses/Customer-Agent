import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

from service.dsh_import import (
    DshAccount,
    DshImportError,
    DshImportOutcome,
    DshShopImporter,
    ImportNode,
    load_accounts,
)

ACCOUNTS = {
    "version": 1,
    "accounts": [
        {
            "id": "acc_pdd_1", "platform": "pdd", "name": "店铺A",
            "loginName": "账号A", "accountType": "seller",
            "egoProfile": "Profile 1", "egoSpace": "店铺-店铺A",
            "lastCheck": {"loggedIn": True},
        },
        {
            "id": "acc_douyin_2", "platform": "douyin", "name": "抖店B",
            "loginName": "19256687691", "accountType": "seller",
            "egoProfile": "Profile 2",
        },
        {
            "id": "acc_douyin_3", "platform": "douyin", "name": "买家号",
            "loginName": "nagisa", "accountType": "buyer",
        },
    ],
}


def write_accounts(directory: Path, payload=ACCOUNTS) -> Path:
    (directory / "accounts.json").write_text(
        json.dumps(payload, ensure_ascii=False), encoding="utf-8"
    )
    return directory


class FakeAccountService:
    def __init__(self):
        self.channels = {}
        self.shops = {}
        self.accounts = {}
        self.statuses = {}

    def get_shop(self, channel, shop_id):
        return self.shops.get((channel, shop_id))

    def get_account(self, channel, shop_id, user_id):
        return self.accounts.get((channel, shop_id, user_id))

    def add_shop(self, channel, shop_id, shop_name, shop_logo, description=None):
        self.shops[(channel, shop_id)] = {"shop_name": shop_name, "shop_logo": shop_logo}
        return True

    def add_account(self, channel, shop_id, user_id, username, password, cookies=None):
        key = (channel, shop_id, user_id)
        if key in self.accounts:
            return False
        self.accounts[key] = {"username": username, "cookies": cookies}
        return True

    def update_account_status(self, channel, shop_id, user_id, status):
        self.statuses[(channel, shop_id, user_id)] = status
        return True


class LoadAccountsTests(unittest.TestCase):
    def test_parses_plugin_json(self):
        with TemporaryDirectory() as directory:
            root = write_accounts(Path(directory))
            accounts = load_accounts(root)

        self.assertEqual(len(accounts), 3)
        first = accounts[0]
        self.assertEqual(first.plugin_id, "acc_pdd_1")
        self.assertEqual(first.channel, "pinduoduo")
        self.assertEqual(first.login_name, "账号A")
        self.assertTrue(first.logged_in)
        self.assertEqual(accounts[1].channel, "douyin")

    def test_missing_directory_raises(self):
        with TemporaryDirectory() as directory:
            with self.assertRaises(DshImportError):
                load_accounts(Path(directory))

    def test_broken_json_raises(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "accounts.json").write_text("{not json", encoding="utf-8")
            with self.assertRaises(DshImportError):
                load_accounts(root)


class ImportRunTests(unittest.TestCase):
    def make_importer(self, directory, service, resolved):
        importer = DshShopImporter(
            data_dir=write_accounts(Path(directory)),
            cookie_reader=lambda profile, domains: {"PASS_ID": "x"},
        )
        importer._resolve = lambda account, cookies: resolved[account.plugin_id]
        return importer

    def test_imports_seller_accounts_and_skips_buyer(self):
        resolved = {
            "acc_pdd_1": ("962734113", "店铺A", "logo", "188382145", "15975646708", 1),
            "acc_douyin_2": ("douyin_抖店B", "抖店B", "", "douyin_19256687691", "19256687691", None),
        }
        with TemporaryDirectory() as directory:
            service = FakeAccountService()
            importer = self.make_importer(directory, service, resolved)
            with mock.patch("service.dsh_import.account_service", service), \
                    mock.patch("service.dsh_import.ego_running", return_value=False):
                outcome = importer.run()

        self.assertEqual(outcome.shops, 2)
        self.assertEqual(outcome.accounts, 2)
        self.assertEqual(outcome.count("success"), 2)
        self.assertEqual(outcome.count("skipped"), 1)
        self.assertIn("买家账号", outcome.nodes[-1].detail)
        self.assertIn(("pinduoduo", "962734113"), service.shops)
        self.assertEqual(service.statuses[("pinduoduo", "962734113", "188382145")], 1)

    def test_second_run_is_idempotent(self):
        resolved = {
            "acc_pdd_1": ("962734113", "店铺A", "logo", "188382145", "15975646708", 1),
            "acc_douyin_2": ("douyin_抖店B", "抖店B", "", "douyin_19256687691", "19256687691", None),
        }
        with TemporaryDirectory() as directory:
            service = FakeAccountService()
            importer = self.make_importer(directory, service, resolved)
            with mock.patch("service.dsh_import.account_service", service), \
                    mock.patch("service.dsh_import.ego_running", return_value=False):
                importer.run()
                second = importer.run()

        self.assertFalse(second.changed)
        self.assertEqual(second.count("skipped"), 3)  # 2 已存在 + 1 买家账号

    def test_ego_running_blocks_import(self):
        with TemporaryDirectory() as directory:
            importer = DshShopImporter(data_dir=write_accounts(Path(directory)))
            with mock.patch("service.dsh_import.ego_running", return_value=True):
                with self.assertRaises(DshImportError):
                    importer.run()

    def test_cookie_reader_falls_back_to_other_profiles(self):
        def reader(profile, domains):
            return {"PASS_ID": "x"} if profile == "Profile 3" else {}

        with TemporaryDirectory() as directory:
            importer = DshShopImporter(
                data_dir=write_accounts(Path(directory)), cookie_reader=reader
            )
            importer._profiles_scanned = True
            importer._profile_names = ["Profile 1", "Profile 3"]
            account = DshAccount(
                plugin_id="acc_pdd_1", platform="pdd", name="店铺A",
                login_name="账号A", account_type="seller",
                ego_profile="Profile 1", ego_space="", logged_in=True,
            )
            cookies = importer._cookies_for(account)

        self.assertEqual(cookies, {"PASS_ID": "x"})


class OutcomeTests(unittest.TestCase):
    def test_summary_lists_all_sections(self):
        outcome = DshImportOutcome(
            shops=1,
            accounts=1,
            nodes=[
                ImportNode("拼多多/店铺A", "success", "店铺A(1)", "账号 A(2)"),
                ImportNode("抖音/买家号", "skipped", detail="买家账号不导入"),
                ImportNode("淘宝/店铺C", "failed", detail="TimeoutError"),
            ],
        )
        text = "\n".join(outcome.summary_lines())

        self.assertIn("新增店铺 1 个", text)
        self.assertIn("新增账号 1 个", text)
        self.assertIn("跳过 1 个", text)
        self.assertIn("失败 1 个", text)
        self.assertIn("TimeoutError", text)
        self.assertEqual(outcome.count("success"), 1)


if __name__ == "__main__":
    unittest.main()
