# Realme USB checks

Unlock the RMX3771 and keep it on the USB data cable. Leave the phone untouched during automated taps, apart from Android authorization and installation prompts. Finish any unsaved work before installing, since updating the app can restart its process.

Run these commands in macOS Terminal from the Saans project folder.

```sh
./Install-Saans.command
```

The installer pins the checksum of the signed `apks/Saans-1.0-release.apk`, installs with `adb install -r`, checks the installed file and starts Saans. It inspects Android speech, microphone permission and printing support. It switches Hindi and English on the login page, uses the local synthetic nurse account for a family search, signs out, checks the synthetic doctor account’s referral board, and signs out again. It stops when it cannot identify a safe control. It never opens a visit, changes consent, submits a review or starts an assessment. Access to a service does not test offline speech packs or actual print quality.

Other commands are available for specific checks.

```sh
./Install-Saans.command --no-login
./Install-Saans.command --skip-install
./Install-Saans.command --grant-mic
./Debug-Saans.command
```

Use `--no-login` for startup and language checks only. Use `--skip-install` to repeat the checks without installing. Use `--grant-mic` only if you want Android to grant microphone permission. No recording is made. Run the debug watcher with Saans already open. It reports exception types and app stack frames until you press Ctrl+C. It does not tap anything.

Each run prints the path to its private summary and JSON report under `mobile/build/phone-checks`. A failed check returns exit code 1. A warning is an unverified capability. The reports omit PINs, phone numbers, patient details, screenshots and raw logs. A failed UI check may leave a demo account open. Sign out on the phone after inspecting the problem.

## If a check stops

- For an unauthorized phone, unlock it and accept the USB debugging prompt for this Mac. If multiple phones are connected, run `adb devices -l` and append `--serial SERIAL` to either launcher.
- For a denied installation, check the phone's USB installation prompt. An incompatible signing key requires a matching build. The script never uninstalls or clears app data.
- If Android blocks UI input or hides the secure screen, open the app and use the debug watcher while navigating manually. Do not delete a saved draft to pass a test.
- If the demo PIN is rejected, stop and check the local demo credentials. The installer makes only one sign-in attempt per account per run.

To exercise the launcher without a phone or AWS, run `python3 mobile/phone/test_check.py`.
