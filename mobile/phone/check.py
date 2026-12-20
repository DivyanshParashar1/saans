"""Real-device smoke checks for the signed Saans APK. No visit or assessment actions."""

import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
APK = ROOT / "apks" / "Saans-1.0-release.apk"
DIGEST = "059e9bf16132d162ecd9f2f47b6d9ef8f15330f626f8150494e6392a77d6b7f0"
PACKAGE = "org.saans.check"
ACTIVITY = PACKAGE + "/.MainActivity"
REPORTS = ROOT / "mobile/build/phone-checks"
DEMO = {"ANM": "9811111111", "MO": "9822222222"}
WAIT = 25


class CheckError(Exception):
    pass


class Report:
    def __init__(self):
        REPORTS.mkdir(parents=True, exist_ok=True)
        self.path = Path(
            tempfile.mkdtemp(
                prefix=dt.datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=REPORTS
            )
        )
        self.results = []

    def add(self, kind, message):
        print(f"[{kind}] {message}", flush=True)
        self.results.append(
            dict(
                time=dt.datetime.now().astimezone().isoformat(timespec="seconds"),
                status=kind,
                detail=message,
            )
        )
        (self.path / "report.json").write_text(
            json.dumps(self.results, indent=2) + "\n"
        )
        with (self.path / "summary.txt").open("a") as f:
            print(f"[{kind}] {message}", file=f)


def command(args, timeout=15, stdin=None, optional=False):
    try:
        p = subprocess.run(
            args,
            input=stdin,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise CheckError(
            "ADB timed out. Check for a USB or install prompt on the unlocked phone."
        ) from None
    except OSError:
        raise CheckError(
            "Could not run ADB. Install Android platform-tools and retry."
        ) from None
    out = p.stdout + "\n" + p.stderr
    if p.returncode and not optional:
        if "unauthorized" in out:
            raise CheckError("Unlock the phone and allow USB debugging for this Mac.")
        if "Operation not permitted" in out:
            raise CheckError(
                "ADB socket denied. Run the launcher directly in macOS Terminal."
            )
        if "SecurityException" in out or "INJECT_EVENTS" in out:
            raise CheckError(
                "Android blocked UI control. Check the phone’s USB debugging security options."
            )
        if "offline" in out or "not found" in out:
            raise CheckError("Device disconnected. Reconnect USB and unlock the phone.")
        raise CheckError(
            "ADB command failed. Check the USB connection and the phone screen."
        )
    return out.strip()


def select_device(devices, serial):
    rows = []
    for line in devices.splitlines():
        cols = line.split()
        if len(cols) < 2 or cols[1] not in (
            "device",
            "offline",
            "unauthorized",
            "recovery",
            "sideload",
        ):
            continue
        if serial:
            if cols[0] != serial:
                continue
        elif (
            cols[0].startswith("emulator-")
            or ":" in cols[0]
            or "_adb-tls-connect" in cols[0]
        ):
            continue
        rows.append(cols[:2])
    if len(rows) > 1:
        raise CheckError(
            "Multiple phones. Use adb devices -l and pass --serial SERIAL."
        )
    return rows[0] if rows else (None, None)


def read_credentials(role):
    f = ROOT / "infra/.demo-credentials"
    if not f.is_file() or f.is_symlink() or f.stat().st_mode & 0o077:
        raise CheckError(
            "Private demo credentials missing or permissions too open. Use --no-login for startup only."
        )
    try:
        account = json.loads(f.read_text())[role]
        number = account["phone"].removeprefix("+91")
        pin = account["pin"]
        if number != DEMO[role] or not re.fullmatch("[0-9]{4}", pin):
            raise ValueError()
        return number, pin
    except (KeyError, ValueError, AttributeError, TypeError):
        raise CheckError("Unexpected demo credentials. No login attempted.") from None


def parse_ui(data):
    start = data.find("<hierarchy")
    end = data.rfind("</hierarchy>")
    if start < 0 or end < 0:
        return []
    try:
        tree = ET.fromstring(data[start : end + len("</hierarchy>")])
    except ET.ParseError:
        return []
    return [n.attrib for n in tree.iter("node") if n.get("package") == PACKAGE]


def label(nodes, *values):
    return next(
        (n for n in nodes if any(n.get(k) in values for k in ("text", "content-desc"))),
        None,
    )


def fields(nodes):
    return [
        n
        for n in nodes
        if n.get("class") == "android.widget.EditText" and n.get("enabled") == "true"
    ]


def center(node):
    if not node or node.get("package") != PACKAGE or node.get("enabled") != "true":
        raise CheckError("Required app control was unavailable. No tap sent.")
    m = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
    if not m:
        raise CheckError("Invalid control bounds. No tap sent.")
    x, y, r, b = map(int, m.groups())
    if x >= r or y >= b:
        raise CheckError("Control is off screen. No tap sent.")
    return (x + r) // 2, (y + b) // 2


def crash_summary(raw, pid):
    # Only return symbolic exceptions and app frames. Never forward Android logs.
    if not pid:
        return []
    result = []
    for line in raw.splitlines():
        if not re.search(r"\s" + re.escape(pid) + r"\s+\d+\s+[A-Z]\s", line):
            continue
        if "FATAL EXCEPTION" in line or "Fatal signal" in line:
            result.append("Fatal app crash")
        match = re.search(r"\b(?:[a-zA-Z_$][\w$]*\.)+[\w$]+(?:Exception|Error)\b", line)
        if match:
            result.append(match[0])
        frame = re.search(r"at (org\.saans\.check\.[\w.$]+\([\w.]+:\d+\))", line)
        if frame:
            result.append(frame[1])
    return list(dict.fromkeys(result))[:14]


class Phone:
    def __init__(self, args, report):
        self.args = args
        self.report = report
        self.pid = None
        self.since = None
        self.adb = shutil.which("adb")
        self.serial = None

    def connect(self):
        if not self.adb:
            raise CheckError("ADB not found. Install Android SDK platform-tools.")
        command([self.adb, "start-server"])
        end = time.monotonic() + 60
        previous = ""
        while True:
            raw = command([self.adb, "devices", "-l"])
            serial, state = select_device(raw, self.args.serial)
            if state == "device":
                self.serial = serial
                break
            if time.monotonic() > end:
                raise CheckError(
                    "No authorized phone after 60 seconds. Check phone USB mode and authorize this Mac."
                )
            if previous != state:
                print(
                    "Unlock the phone and accept the USB debugging prompt."
                    if state == "unauthorized"
                    else "Waiting for a USB phone. Use a data cable with file transfer enabled.",
                    flush=True,
                )
                previous = state
            time.sleep(2)
        sdk = self.shell("getprop ro.build.version.sdk")
        model = self.shell("getprop ro.product.model")
        if not sdk.isdigit() or int(sdk) < 31:
            raise CheckError("Android 12 or newer is required.")
        if not self.args.serial and "RMX3771" not in model and "RMX3771" not in raw:
            raise CheckError(
                "Unexpected phone model. Select the intended device explicitly with --serial SERIAL."
            )
        self.report.add("PASS", f"Authorized Android device on API {sdk}")
        if self.shell("getprop sys.boot_completed") != "1":
            raise CheckError("Wait for the device to finish starting, then retry.")

    def call(self, *args, **kw):
        return command([self.adb, "-s", self.serial, *args], **kw)

    def shell(self, cmd, **kw):
        return self.call("shell", cmd, **kw)

    def install(self):
        if not APK.is_file() or hashlib.sha256(APK.read_bytes()).hexdigest() != DIGEST:
            raise CheckError(
                "Saans APK missing or changed. Stopped before installing."
            )
        self.report.add("PASS", "Verified signed Saans APK checksum")
        if not self.args.skip_install:
            print(
                "Installing the APK. Approve the phone’s USB installation prompt if shown.",
                flush=True,
            )
            raw = self.call("install", "-r", str(APK), timeout=160, optional=True)
            if "Success" not in raw.splitlines():
                err = re.search(r"INSTALL_(?:FAILED|PARSE_FAILED)_[A-Z0-9_]+", raw)
                cause = err[0] if err else "No installation confirmation"
                raise CheckError(
                    cause
                    + ". Existing app data was not cleared. Check the phone’s Install via USB setting or signing certificate."
                )
        package = self.shell("pm path " + PACKAGE)
        path = next(
            (
                p[8:]
                for p in package.splitlines()
                if p.startswith("package:") and p.endswith("/base.apk")
            ),
            None,
        )
        if not path or not re.fullmatch(r"/[\w/=.~+\-]+", path):
            raise CheckError("Android did not report the installed Saans package.")
        check = self.shell("sha256sum " + path, optional=True).split()
        if not check or check[0] != DIGEST:
            raise CheckError(
                "Could not confirm that the installed APK matches the signed build. Skipping UI automation."
            )
        self.report.add("PASS", "Verified the installed APK byte for byte")

    def capabilities(self):
        perm = "android.permission.RECORD_AUDIO"
        if self.args.grant_mic:
            self.shell("pm grant " + PACKAGE + " " + perm, optional=True)
        info = self.shell("dumpsys package " + PACKAGE, optional=True)
        if perm + ": granted=true" in info:
            self.report.add("PASS", "Microphone permission granted")
        else:
            self.report.add(
                "WARN",
                "Microphone permission is off or unavailable. Allow it in the app before voice testing.",
            )
        for action, name in [
            ("android.speech.RecognitionService", "Speech recognition"),
            ("android.intent.action.TTS_SERVICE", "Text to speech"),
        ]:
            raw = self.shell(
                "cmd package query-services --brief -a " + action, optional=True
            )
            ok = bool(re.search(r"[a-zA-Z][\w.]+/[\w.$]+", raw))
            self.report.add(
                "PASS" if ok else "WARN",
                name
                + (" service detected" if ok else " service could not be confirmed"),
            )
        spool = self.shell("pm path com.android.printspooler", optional=True)
        self.report.add(
            "PASS" if "package:" in spool else "WARN",
            "Android print service "
            + ("present" if "package:" in spool else "not detected"),
        )

    def focus(self):
        state = self.shell("dumpsys window windows", optional=True)
        if "mCurrentFocus=" not in state:
            state = self.shell("dumpsys window", optional=True)
        return bool(
            re.search(r"mCurrentFocus=[^\n]*\b" + re.escape(PACKAGE) + r"/", state)
        )

    def launch(self):
        self.since = self.shell("date '+%m-%d %H:%M:%S.000'")
        start = self.shell("am start -W -n " + ACTIVITY, timeout=40)
        if "Status: ok" not in start or "Error:" in start:
            raise CheckError("Android failed to start MainActivity.")
        ms = re.search(r"TotalTime:\s*(\d+)", start)
        time.sleep(1.8)
        self.pid = self.shell("pidof -s " + PACKAGE, optional=True)
        if not self.pid.isdigit():
            self.pid = None
            raise CheckError("App exited on launch. Inspect the crash summary.")
        self.report.add(
            "PASS", "MainActivity started" + (f" in {ms[1]} ms" if ms else "")
        )
        if not self.focus():
            raise CheckError(
                "Saans is not in front. Unlock the screen and dismiss any phone dialogs, then rerun."
            )

    def ui(self):
        # Dump to a private, short-lived device file. Never save the screen or XML to the host.
        name = "/data/local/tmp/saans-" + os.urandom(8).hex() + ".xml"
        raw = self.shell(
            f'umask 077; trap "rm -f {name}" EXIT; uiautomator dump {name} >/dev/null 2>&1 && cat {name}',
            optional=True,
            timeout=14,
        )
        return parse_ui(raw)

    def wait(self, predicate, description, timeout=WAIT):
        end = time.monotonic() + timeout
        while True:
            nodes = self.ui()
            if label(nodes, "Wrong phone or PIN", "नंबर या पिन गलत है"):
                raise CheckError(
                    "The demo account was rejected. No automatic PIN retry."
                )
            if label(
                nodes,
                "Check your connection and try again.",
                "कनेक्शन जाँचें और फिर कोशिश करें।",
                "Offline",
                "ऑफ़लाइन",
            ):
                raise CheckError(
                    "The phone reports a connectivity problem. Check its internet access."
                )
            if label(
                nodes,
                "Could not open the draft",
                "ड्राफ़्ट नहीं खुला",
                "Discard draft and continue",
                "ड्राफ़्ट हटाकर आगे बढ़ें",
            ):
                raise CheckError(
                    "A saved draft requires review. It was left untouched."
                )
            if predicate(nodes):
                return nodes
            if time.monotonic() >= end:
                raise CheckError(
                    "Could not verify "
                    + description
                    + ". Check the phone for a saved draft, keyboard, dialog or protected UI. No blind taps sent."
                )
            time.sleep(0.4)

    def tap(self, node):
        x, y = center(node)
        if not self.focus():
            raise CheckError("Focus left Saans. No tap sent.")
        self.shell(f"input tap {x} {y}")
        time.sleep(0.35)

    def digits(self, node, value, secret=False):
        if not re.fullmatch("[0-9]{4}" if secret else "[0-9]{10}", value):
            raise CheckError("Invalid demo input")
        if node.get("text") or (node.get("password") == "true") != secret:
            raise CheckError(
                "Expected an empty app field. Existing input was not overwritten."
            )
        self.tap(node)
        nodes = self.wait(
            lambda ns: any(
                f.get("focused") == "true"
                and (f.get("password") == "true") == secret
                and not f.get("text")
                for f in fields(ns)
            ),
            "focused input",
            8,
        )
        if not self.focus() or not nodes:
            raise CheckError("Unexpected foreground app. No input sent.")
        # The demo PIN is never placed in the Mac process arguments or persisted in diagnostics.
        result = self.call(
            "shell", "-T", stdin="input text " + value + "\nexit\n", optional=True
        )
        if "SecurityException" in result or "INJECT_EVENTS" in result:
            raise CheckError(
                "The phone blocked USB input. Check USB debugging security settings."
            )
        time.sleep(0.4)
        ime = self.shell("dumpsys input_method", optional=True)
        if re.search(r"(?:mInputShown|isInputViewShown|mIsInputViewShown)=true", ime):
            self.shell("input keyevent KEYCODE_BACK")
            time.sleep(0.4)

    def language(self):
        start = self.wait(
            lambda ns: label(ns, "Welcome", "नमस्ते") and len(fields(ns)) == 2,
            "the login page",
            14,
        )
        self.original_hindi = bool(label(start, "नमस्ते"))
        if label(start, "Welcome"):
            self.tap(label(start, "हिन्दी"))
            start = self.wait(lambda ns: label(ns, "नमस्ते"), "Hindi login")
        self.tap(label(start, "English"))
        self.wait(
            lambda ns: label(ns, "Welcome")
            and label(ns, "Sign in")
            and len(fields(ns)) == 2,
            "English login",
        )
        self.report.add("PASS", "Hindi and English login screens rendered")

    def restore_language(self):
        if self.original_hindi:
            nodes = self.wait(
                lambda ns: label(ns, "Welcome", "नमस्ते"), "return to login", 10
            )
            if label(nodes, "Welcome"):
                self.tap(label(nodes, "हिन्दी"))
                self.wait(lambda ns: label(ns, "नमस्ते"), "restored Hindi login", 10)

    def login(self, role):
        number, pin = read_credentials(role)
        nodes = self.wait(
            lambda ns: label(ns, "Welcome") and len(fields(ns)) == 2, "login fields"
        )
        self.digits(fields(nodes)[0], number)
        nodes = self.wait(
            lambda ns: label(ns, "Welcome")
            and any(f.get("text") == number for f in fields(ns)),
            "demo phone entry",
            10,
        )
        secret = next((f for f in fields(nodes) if f.get("password") == "true"), None)
        if secret is None:
            raise CheckError("Could not confirm the PIN field. No PIN sent.")
        self.digits(secret, pin, True)
        nodes = self.wait(
            lambda ns: label(ns, "Sign in")
            and len(fields(ns)) == 2
            and any(
                f.get("password") == "true" and len(f.get("text", "")) == 4
                for f in fields(ns)
            ),
            "masked PIN entry",
            10,
        )
        self.tap(label(nodes, "Sign in"))
        if role == "ANM":
            nodes = self.wait(
                lambda ns: label(ns, "Find child") and len(fields(ns)) == 1,
                "nurse search screen",
                35,
            )
            self.report.add("PASS", "Demo nurse signed in")
            self.digits(fields(nodes)[0], "9833333333")
            nodes = self.wait(
                lambda ns: label(ns, "Search")
                and any(f.get("text") == "9833333333" for f in fields(ns)),
                "synthetic family number",
                10,
            )
            self.tap(label(nodes, "Search"))
            self.wait(
                lambda ns: any(n.get("text", "").startswith("Kavita") for n in ns)
                and label(ns, "Aarav", "Diya", "Start check"),
                "synthetic family lookup",
                35,
            )
            self.report.add(
                "PASS",
                "Synthetic family found through the phone API. No visit started.",
            )
        else:
            self.wait(
                lambda ns: label(ns, "Referrals")
                and any(
                    n.get("text", "").startswith(
                        (
                            "No referrals for this date",
                            "Arrival unconfirmed",
                            "Outstanding reviews",
                        )
                    )
                    for n in ns
                ),
                "loaded doctor board",
                35,
            )
            self.report.add("PASS", "Doctor signed in and referral board loaded")
        self.logout()

    def logout(self):
        nodes = self.wait(
            lambda ns: label(ns, "Exit") and label(ns, "Find child", "Referrals"),
            "safe sign-out screen",
            10,
        )
        self.tap(label(nodes, "Exit"))
        nodes = self.wait(
            lambda ns: label(ns, "Sign out?") and label(ns, "Yes"),
            "sign-out dialog",
            10,
        )
        self.tap(label(nodes, "Yes"))
        self.wait(lambda ns: label(ns, "Welcome", "नमस्ते"), "sign-out completion")
        self.report.add("PASS", "Signed out")

    def diagnostics(self):
        if not self.serial or not self.since:
            return
        if re.fullmatch(r"\d\d-\d\d \d\d:\d\d:\d\d\.000", self.since):
            logs = self.shell(
                "logcat -b crash -d -v threadtime -T '" + self.since + "'",
                optional=True,
            )
            events = self.shell(
                "logcat -b events -d -v threadtime -T '"
                + self.since
                + "' am_anr:I '*:S'",
                optional=True,
            )
            if any(
                "am_anr" in line and PACKAGE + "," in line
                for line in events.splitlines()
            ):
                self.report.add(
                    "FAIL", "Android reported that Saans stopped responding"
                )
            match = re.search(r"Process: " + re.escape(PACKAGE) + r", PID: (\d+)", logs)
            if match:
                self.report.add("FAIL", "App crash detected")
                for item in crash_summary(logs, match[1]):
                    self.report.add("TRACE", item)
        if self.pid:
            if self.shell("pidof -s " + PACKAGE, optional=True) != self.pid:
                self.report.add("FAIL", "App stopped or restarted during the check")
                return
            mem = self.shell("dumpsys meminfo " + PACKAGE, optional=True)
            pss = re.search(r"TOTAL PSS:\s*([0-9,]+)", mem)
            if pss:
                self.report.add("INFO", "App memory PSS " + pss[1] + " KB")
            gfx = self.shell("dumpsys gfxinfo " + PACKAGE, optional=True)
            jank = re.search(r"Janky frames:\s*([0-9]+\s*\([\d.]+%\))", gfx)
            if jank:
                self.report.add("INFO", "Janky frames " + jank[1])
            self.report.add("PASS", "App process remained alive")

    def watch(self):
        self.pid = self.shell("pidof -s " + PACKAGE, optional=True)
        if not self.pid.isdigit():
            self.pid = None
            raise CheckError("Open Saans first, then start the debug watcher.")
        self.since = self.shell("date '+%m-%d %H:%M:%S.000'")
        self.report.add("INFO", "Watching Saans errors. Press Ctrl+C to finish.")
        seen = set()
        while True:
            if self.shell("pidof -s " + PACKAGE, optional=True) != self.pid:
                raise CheckError("The app process exited or restarted.")
            raw = self.call(
                "logcat",
                "-d",
                "-v",
                "threadtime",
                "--pid=" + self.pid,
                "-t",
                "100",
                "*:W",
                optional=True,
            )
            for item in crash_summary(raw, self.pid):
                if item not in seen:
                    seen.add(item)
                    self.report.add("TRACE", item)
            time.sleep(3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--serial",
        default=os.environ.get("ANDROID_SERIAL"),
        help="explicit ADB serial for multiple devices",
    )
    parser.add_argument(
        "--skip-install",
        action="store_true",
        help="verify and check an already installed matching APK",
    )
    parser.add_argument(
        "--no-login", action="store_true", help="stop after both login screens"
    )
    parser.add_argument(
        "--grant-mic",
        action="store_true",
        help="grant Saans microphone permission without recording",
    )
    parser.add_argument(
        "--watch",
        action="store_true",
        help="observe the open app without reinstalling or entering any data",
    )
    args = parser.parse_args()
    os.umask(0o077)
    report = Report()
    phone = Phone(args, report)
    try:
        phone.connect()
        if args.watch:
            phone.watch()
        else:
            phone.install()
            phone.capabilities()
            phone.launch()
            phone.language()
            if not args.no_login:
                for role in ("ANM", "MO"):
                    phone.login(role)
            phone.restore_language()
            report.add(
                "INFO",
                "No visit, MedGemma, voice recording, assessment, printing or referral changes were requested.",
            )
    except KeyboardInterrupt:
        report.add("INFO" if args.watch else "FAIL", "Stopped by operator")
    except CheckError as exc:
        report.add("FAIL", str(exc))
    except Exception as exc:
        report.add(
            "FAIL",
            "Unexpected " + type(exc).__name__ + ". No raw device content recorded.",
        )
    finally:
        try:
            phone.diagnostics()
        except Exception:
            report.add(
                "WARN", "Could not finish diagnostics. Check the USB connection."
            )
    failed = any(row["status"] == "FAIL" for row in report.results)
    warn = any(row["status"] == "WARN" for row in report.results)
    print("FAILED" if failed else "FINISHED WITH WARNINGS" if warn else "FINISHED")
    print("Report:", report.path / "summary.txt")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
