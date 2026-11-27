"""The Wi-Fi password rule against NetworkManager's: WPA-PSK takes 8 to 63
bytes of passphrase or a 64-digit hex key; SAE takes any non-empty one."""

import sys
import unittest
from pathlib import Path

sys.path.insert(
    0,
    str(Path(__file__).resolve().parent.parent / "big-recovery/usr/share/big-recovery"),
)

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from big_recovery.wifi_agent import password_accepted


class TestPasswordRule(unittest.TestCase):
    def test_table(self):
        cases = [
            ("wpa-psk", "", False),
            ("wpa-psk", "1234567", False),
            ("wpa-psk", "12345678", True),
            ("wpa-psk", "a" * 63, True),
            ("wpa-psk", "z" * 64, False),  # 64 characters must be hex
            ("wpa-psk", "0123456789abcdef" * 4, True),
            ("wpa-psk", "ç" * 31, True),  # 62 bytes
            ("wpa-psk", "ç" * 32, False),  # 64 bytes, not hex
            ("wpa-psk", "ç" * 40, False),  # 80 bytes
            ("sae", "", False),
            ("sae", "1234567", True),
            ("sae", "z" * 70, True),
        ]
        for key_mgmt, text, accepted in cases:
            with self.subTest(key_mgmt=key_mgmt, size=len(text.encode())):
                self.assertEqual(password_accepted(key_mgmt, text), accepted)


if __name__ == "__main__":
    unittest.main()
