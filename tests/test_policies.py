"""Every program run as root asks for an administrator's password; only the
recovery's also takes it from a session that is not the one at the screen."""

import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULES = {
    "br.com.biglinux.recovery.root-helper": (
        "/usr/lib/big-recovery/root-helper",
        ("auth_admin", "auth_admin", "auth_admin"),
    ),
    "br.com.biglinux.btrfs-snapshot": (
        "/usr/bin/big-btrfs-snapshot",
        ("no", "no", "auth_admin_keep"),
    ),
    "br.com.biglinux.btrfs-snapshot.other-system": (
        "/usr/lib/big-btrfs-snapshot/other-system",
        ("no", "no", "auth_admin"),
    ),
    "br.com.biglinux.free-space": (
        "/usr/bin/big-free-space",
        ("no", "no", "auth_admin"),
    ),
}


class Policies(unittest.TestCase):
    def test_rules(self):
        found = {}
        for policy in ROOT.glob("big-*/usr/share/polkit-1/actions/*.policy.in"):
            for action in ET.parse(policy).getroot().iter("action"):
                annotations = {a.get("key"): a.text for a in action.iter("annotate")}
                found[action.get("id")] = (
                    annotations["org.freedesktop.policykit.exec.path"],
                    tuple(
                        action.findtext(f"defaults/allow_{session}")
                        for session in ("any", "inactive", "active")
                    ),
                )
        self.assertEqual(found, RULES)
