"""Linux browser sandbox flag tests; no browser or network required."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from Channel.douyin.utils.API import product_source
from utils import platform_runtime


class SandboxArgsTests(unittest.TestCase):
    def test_non_linux_never_adds_flags(self):
        with mock.patch.object(platform_runtime.sys, "platform", "darwin"):
            self.assertEqual(
                platform_runtime.sandbox_args("/Applications/Google Chrome"),
                [],
            )

    def test_missing_executable_returns_empty(self):
        self.assertEqual(platform_runtime.sandbox_args(None), [])

    def test_usable_setuid_helper_keeps_sandbox(self):
        with mock.patch.object(
            platform_runtime, "_sandbox_helper_usable", return_value=True
        ), mock.patch.object(platform_runtime.sys, "platform", "linux"):
            self.assertEqual(
                platform_runtime.sandbox_args("/opt/google/chrome/google-chrome"),
                [],
            )

    def test_no_helper_but_working_userns_keeps_sandbox(self):
        with mock.patch.object(
            platform_runtime, "_sandbox_helper_usable", return_value=False
        ), mock.patch.object(
            platform_runtime, "_userns_sandbox_restricted", return_value=False
        ), mock.patch.object(platform_runtime.sys, "platform", "linux"):
            self.assertEqual(
                platform_runtime.sandbox_args("/home/u/.local/bin/google-chrome"),
                [],
            )

    def test_helper_and_userns_both_blocked_disables_sandbox(self):
        with mock.patch.object(
            platform_runtime, "_sandbox_helper_usable", return_value=False
        ), mock.patch.object(
            platform_runtime, "_userns_sandbox_restricted", return_value=True
        ), mock.patch.object(platform_runtime.sys, "platform", "linux"):
            self.assertEqual(
                platform_runtime.sandbox_args("/home/u/.local/bin/google-chrome"),
                ["--no-sandbox"],
            )

    def test_proc_flag_reads_kernel_switch(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "flag"
            path.write_text("1\n", encoding="utf-8")
            self.assertTrue(platform_runtime._proc_flag(str(path)))
            path.write_text("0\n", encoding="utf-8")
            self.assertFalse(platform_runtime._proc_flag(str(path)))
            path.write_text("2\n", encoding="utf-8")
            self.assertIsNone(platform_runtime._proc_flag(str(path)))
        self.assertIsNone(
            platform_runtime._proc_flag("/nonexistent/kernel/flag")
        )

    def test_system_chromium_stays_ahead_of_user_chrome(self):
        paths = platform_runtime._linux_browser_paths()["chrome"]
        self.assertLess(
            paths.index(Path("/usr/bin/chromium")),
            paths.index(Path.home() / ".local/bin/google-chrome"),
        )


class ProductSourceArgsTests(unittest.TestCase):
    def test_product_browser_gets_sandbox_args(self):
        with tempfile.TemporaryDirectory() as directory:
            source = product_source.DouyinProductSource(
                shop_id="shop",
                user_id="user",
                profile_dir=Path(directory),
                browser_path=Path("/home/u/.local/bin/google-chrome"),
            )
            with mock.patch.object(
                product_source,
                "sandbox_args",
                return_value=["--no-sandbox"],
            ):
                args = source._browser_args(9222)
        self.assertIn("--no-sandbox", args)
        self.assertEqual(args[-1], "about:blank")


if __name__ == "__main__":
    unittest.main()
