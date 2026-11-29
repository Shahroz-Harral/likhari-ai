"""Unit tests for the macOS Likhari.app bundle builder."""

from __future__ import annotations

import plistlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.build_macos_app import build_app  # noqa: E402


@unittest.skipUnless(sys.platform == "darwin", "macOS-only .app bundle test")
class TestMacOSAppBuild(unittest.TestCase):
    def test_build_app_bundle_structure(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_path = build_app(out_dir=Path(tmp))
            self.assertTrue((app_path / "Contents" / "Info.plist").is_file())
            self.assertTrue((app_path / "Contents" / "MacOS" / "Likhari").is_file())
            self.assertTrue((app_path / "Contents" / "Resources" / "Likhari.icns").is_file())

            with (app_path / "Contents" / "Info.plist").open("rb") as f:
                plist = plistlib.load(f)

            self.assertEqual(plist["CFBundleIdentifier"], "com.likhari.dictation")
            self.assertTrue(plist["LSUIElement"])
            self.assertIn("NSMicrophoneUsageDescription", plist)


if __name__ == "__main__":
    unittest.main()
