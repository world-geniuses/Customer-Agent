"""Version source consistency tests."""
import importlib.util
import re
import tomllib
import unittest
from pathlib import Path

from utils.version import __version__

ROOT = Path(__file__).resolve().parents[1]


def _load_script(name: str):
    path = ROOT / "scripts" / name
    spec = importlib.util.spec_from_file_location(
        f"build_script_{path.stem}", path
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class VersionTests(unittest.TestCase):
    def test_version_is_semver(self):
        self.assertRegex(__version__, r"^\d+\.\d+\.\d+$")

    def test_pyproject_matches_runtime_version(self):
        with (ROOT / "pyproject.toml").open("rb") as handle:
            project = tomllib.load(handle)["project"]
        self.assertEqual(project["version"], __version__)

    def test_build_scripts_read_the_same_version(self):
        self.assertEqual(
            _load_script("build_win_exe.py").read_code_version(), __version__
        )
        self.assertEqual(
            _load_script("build_mac_app.py").read_code_version(), __version__
        )

    def test_spec_falls_back_to_pyproject_version(self):
        spec_text = (ROOT / "scripts" / "agent_customer.spec").read_text(
            encoding="utf-8"
        )
        self.assertIn('["project"]["version"]', spec_text)


if __name__ == "__main__":
    unittest.main()
