"""Simulate ADB without connecting to a phone, making network requests or reading demo PINs."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check


class Device:
    def __init__(self):
        self.page = "hindi"
        self.nodes = {}
        self.focus = ""
        self.values = {}
        self.taps = []
        self.hash = check.DIGEST
        self.dialog = False
        self.front = True

    def ui(self):
        root = ET.Element("hierarchy")
        self.nodes = {}

        def add(text, field="", secret=False):
            x = len(self.nodes) * 80
            self.nodes[x + 20] = field or text
            node = ET.SubElement(
                root,
                "node",
                {
                    "package": check.PACKAGE,
                    "enabled": "true",
                    "bounds": f"[{x},0][{x + 40},40]",
                    "text": text,
                    "class": "android.widget.TextView",
                    "password": "false",
                },
            )
            if field:
                val = self.values.get(field, "")
                node.attrib.update(
                    {
                        "class": "android.widget.EditText",
                        "text": "•" * len(val) if secret else val,
                        "password": str(secret).lower(),
                        "focused": str(field == self.focus).lower(),
                    }
                )

        if self.dialog:
            add("Sign out?")
            add("Yes")
        elif self.page in ("hindi", "login"):
            add("नमस्ते" if self.page == "hindi" else "Welcome")
            add("English" if self.page == "hindi" else "हिन्दी")
            add("", "phone")
            add("", "pin", True)
            add("Sign in")
        elif self.page == "nurse":
            add("Exit")
            add("Find child")
            add("", "family")
            add("Search")
            if self.values.get("searched"):
                add("Kavita · synthetic")
                add("Diya")
                add("Start check")
        elif self.page == "doctor":
            add("Exit")
            add("Referrals")
            add("No referrals for this date.")
        else:
            add("Could not open the draft")
        return ET.tostring(root, encoding="unicode")

    def __call__(self, args, stdin=None, **kw):
        if args[1] == "start-server":
            return ""
        if args[1] == "devices":
            return "List of devices attached\nusb1 device usb:1 model:RMX3771"
        assert args[1:3] == ["-s", "usb1"]
        assert "5555" not in str(args) and "9811111111" not in str(args)
        if args[3] == "install":
            assert args[4] == "-r" and len(args) == 6
            return "Performing Streamed Install\nSuccess"
        if args[3] == "logcat":
            return ""
        assert args[3] == "shell"
        cmd = args[4]
        if cmd.startswith("logcat "):
            return ""
        if cmd.startswith("umask"):
            return self.ui()
        if cmd.startswith("input tap"):
            field = self.nodes[int(cmd.split()[2])]
            self.taps.append(field)
            if field in ("phone", "family", "pin"):
                self.focus = field
            elif field == "English":
                self.page = "login"
            elif field == "हिन्दी":
                self.page = "hindi"
            elif field == "Sign in":
                self.page = (
                    "nurse" if self.values["phone"] == check.DEMO["ANM"] else "doctor"
                )
                assert self.values["pin"] == "5555"
                self.values = {}
            elif field == "Search":
                assert self.values["family"] == "9833333333"
                self.values["searched"] = True
            elif field == "Exit":
                self.dialog = True
            elif field == "Yes":
                self.dialog = False
                self.page = "login"
                self.values = {}
            else:
                raise AssertionError("Unsafe tap")
            return ""
        if cmd == "-T":
            self.values[self.focus] = stdin.splitlines()[0].split()[-1]
            return ""
        if cmd.startswith("dumpsys window"):
            return (
                "mCurrentFocus=Window{test u0 "
                + (check.ACTIVITY if self.front else "other/.Activity")
                + "}"
            )
        if cmd.startswith("cmd package query-services"):
            return "com.example.speech/.Engine"
        if cmd.startswith("date "):
            return "12-20 12:00:00.000"
        return {
            "getprop ro.build.version.sdk": "35",
            "getprop ro.product.model": "RMX3771",
            "getprop sys.boot_completed": "1",
            "pm path " + check.PACKAGE: "package:/data/app/Test/base.apk",
            "sha256sum /data/app/Test/base.apk": self.hash,
            "dumpsys package "
            + check.PACKAGE: "android.permission.RECORD_AUDIO: granted=true",
            "pm path com.android.printspooler": "package:/test",
            "am start -W -n " + check.ACTIVITY: "Status: ok\nTotalTime: 700",
            "pidof -s " + check.PACKAGE: "345",
            "dumpsys input_method": "mInputShown=false",
            "dumpsys meminfo " + check.PACKAGE: "TOTAL PSS: 230000",
            "dumpsys gfxinfo " + check.PACKAGE: "Janky frames: 2 (0.01%)",
        }[cmd]


class PhoneChecks(unittest.TestCase):
    def exercise(self, d, *args):
        with (
            tempfile.TemporaryDirectory() as td,
            patch.object(check, "REPORTS", Path(td)),
            patch.object(check, "command", d),
            patch.object(check.shutil, "which", return_value="adb"),
            patch.object(
                check, "read_credentials", lambda role: (check.DEMO[role], "5555")
            ),
            patch.object(check.time, "sleep"),
            patch.object(sys, "argv", ["test", *args]),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            rc = check.main()
            reports = "".join(p.read_text() for p in Path(td).rglob("*") if p.is_file())
            self.assertNotRegex(reports, "5555|98[0-9]{8}|Kavita|Diya|<hierarchy|usb1")
            return rc, reports

    def test_full(self):
        d = Device()
        rc, report = self.exercise(d)
        self.assertEqual(rc, 0, report)
        self.assertEqual(d.page, "hindi")
        self.assertNotIn("Start check", d.taps)
        self.assertEqual(d.taps.count("Sign in"), 2)
        self.assertIn("referral board loaded", report)

    def test_no_login(self):
        d = Device()
        rc, report = self.exercise(d, "--no-login")
        self.assertEqual(rc, 0, report)
        self.assertEqual(d.taps, ["English", "हिन्दी"])

    def test_wrong_apk(self):
        d = Device()
        d.hash = "different"
        self.assertEqual(self.exercise(d)[0], 1)
        self.assertEqual(d.taps, [])

    def test_draft(self):
        d = Device()
        d.page = "recovery"
        self.assertEqual(self.exercise(d)[0], 1)
        self.assertEqual(d.taps, [])

    def test_wrong_window(self):
        d = Device()
        d.front = False
        self.assertEqual(self.exercise(d)[0], 1)
        self.assertEqual(d.taps, [])

    def test_usb(self):
        self.assertEqual(
            check.select_device("usb1 unauthorized usb:1", None)[1], "unauthorized"
        )
        self.assertEqual(
            check.select_device("emulator-5554 device", None), (None, None)
        )
        with self.assertRaises(check.CheckError):
            check.select_device("usb1 device\nusb2 device", None)

    def test_crash_filter(self):
        logs = "12-20 15:22:02.123  432  439 E AndroidRuntime: java.lang.IllegalStateException: 9811111111\n"
        logs += "12-20 15:22:02.123  432  439 E AndroidRuntime: at org.saans.check.MainActivity.onResume(MainActivity.kt:51)\n"
        logs += (
            "12-20 15:22:02.124  111  222 E AndroidRuntime: java.lang.OtherException\n"
        )
        self.assertEqual(
            check.crash_summary(logs, "432"),
            [
                "java.lang.IllegalStateException",
                "org.saans.check.MainActivity.onResume(MainActivity.kt:51)",
            ],
        )

    def test_parser_ignores_other_apps(self):
        self.assertEqual(
            check.parse_ui(
                '<hierarchy><node package="other" text="Sign in"/></hierarchy>'
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
