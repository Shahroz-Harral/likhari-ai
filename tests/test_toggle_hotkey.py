"""Unit tests for hands-free toggle hotkey support."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from pynput import keyboard

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from likhari.config import default_config  # noqa: E402
from likhari.hotkey import PushToTalk  # noqa: E402
from likhari.settings import SettingsWindow, TOGGLE_HOTKEY_CHOICES  # noqa: E402


class TestToggleHotkey(unittest.TestCase):
    def test_ptt_press_and_release(self) -> None:
        events: list[str] = []
        ptt = PushToTalk(
            on_press=lambda: events.append("press"),
            on_release=lambda: events.append("release"),
            on_toggle=lambda: events.append("toggle"),
        )

        ptt._handle_press(keyboard.Key.alt_r)
        ptt._handle_release(keyboard.Key.alt_r)

        self.assertEqual(events, ["press", "release"])
        self.assertFalse(ptt.is_toggle_mode)

    def test_ptt_promoted_to_toggle_and_stopped_by_second_combo(self) -> None:
        events: list[str] = []
        ptt = PushToTalk(
            on_press=lambda: events.append("press"),
            on_release=lambda: events.append("release"),
            on_toggle=lambda: events.append("toggle"),
        )

        # User presses Right Option, then Space -> promotes to toggle mode
        ptt._handle_press(keyboard.Key.alt_r)
        ptt._handle_press(keyboard.Key.space)
        ptt._handle_release(keyboard.Key.space)
        ptt._handle_release(keyboard.Key.alt_r)

        self.assertEqual(events, ["press", "toggle"])
        self.assertTrue(ptt.is_toggle_mode)

        # Stray Right Option tap while in toggle mode must NOT stop recording
        ptt._handle_press(keyboard.Key.alt_r)
        ptt._handle_release(keyboard.Key.alt_r)
        self.assertEqual(events, ["press", "toggle"])
        self.assertTrue(ptt.is_toggle_mode)

        # Pressing Right Option + Space again stops recording
        ptt._handle_press(keyboard.Key.alt_r)
        ptt._handle_press(keyboard.Key.space)
        ptt._handle_release(keyboard.Key.space)
        ptt._handle_release(keyboard.Key.alt_r)

        self.assertEqual(events, ["press", "toggle", "release"])
        self.assertFalse(ptt.is_toggle_mode)

    def test_independent_toggle_combo_starts_and_stops(self) -> None:
        events: list[str] = []
        ptt = PushToTalk(
            on_press=lambda: events.append("press"),
            on_release=lambda: events.append("release"),
            on_toggle=lambda: events.append("toggle"),
            key="Key.alt_r",
            toggle_key="Key.ctrl_r+Key.space",
        )

        ptt._handle_press(keyboard.Key.ctrl_r)
        ptt._handle_press(keyboard.Key.space)
        ptt._handle_release(keyboard.Key.space)
        ptt._handle_release(keyboard.Key.ctrl_r)

        self.assertEqual(events, ["press", "toggle"])
        self.assertTrue(ptt.is_toggle_mode)

        ptt._handle_press(keyboard.Key.ctrl_r)
        ptt._handle_press(keyboard.Key.space)
        ptt._handle_release(keyboard.Key.space)
        ptt._handle_release(keyboard.Key.ctrl_r)

        self.assertEqual(events, ["press", "toggle", "release"])
        self.assertFalse(ptt.is_toggle_mode)

    def test_disable_toggle_hotkey(self) -> None:
        events: list[str] = []
        ptt = PushToTalk(
            on_press=lambda: events.append("press"),
            on_release=lambda: events.append("release"),
            on_toggle=lambda: events.append("toggle"),
        )
        ptt.set_toggle_key("none")

        ptt._handle_press(keyboard.Key.alt_r)
        ptt._handle_press(keyboard.Key.space)
        ptt._handle_release(keyboard.Key.space)
        ptt._handle_release(keyboard.Key.alt_r)

        self.assertEqual(events, ["press", "release"])
        self.assertFalse(ptt.is_toggle_mode)

    def test_default_config_has_toggle_hotkey(self) -> None:
        cfg = default_config()
        self.assertEqual(cfg.get("toggle_hotkey"), "Key.alt_r+Key.space")

    def test_settings_window_toggle_hotkey_dirty_tracking(self) -> None:
        cfg = default_config()
        with patch("likhari.settings.get_api_key", return_value=None):
            win = SettingsWindow(initial_config=cfg, on_apply=lambda _c, _k: None)
            win._build()
            try:
                win._refresh_dirty()
                self.assertFalse(win._dirty)
                win._toggle_hotkey_var.set(TOGGLE_HOTKEY_CHOICES[1][0])
                win._mark_dirty()
                self.assertTrue(win._dirty)
                collected, _ = win._collect_current()
                self.assertEqual(collected["toggle_hotkey"], TOGGLE_HOTKEY_CHOICES[1][1])
            finally:
                if win._root is not None:
                    win._root.destroy()


if __name__ == "__main__":
    unittest.main()
