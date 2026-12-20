# Saans · साँस Android build

The AWS CodeBuild project `saans-android-standalone` runs in Sydney (`ap-southeast-2`). The build runs Kotlin, the Compose compiler, JUnit, D8 and Android SDK packaging tools directly. No signing key is uploaded.

## Inputs

Run `source.py` with an empty directory. It stages current Kotlin sources, tests, app resources, dependency checksums and the debug configuration. It uses the existing SDK and AndroidX build cache for library resource IDs, merged values, manifest entries and native libraries.

CodeBuild runs AAPT2 to compile the app icon and library resources. It links them with the merged manifest, generates the app R class and recompiles the Kotlin and DEX files. Changes to the app's label, icon and artwork are picked up from source. Refresh the cached intermediates before changing dependencies, SDK targets, manifest components or permissions.

```sh
stage=$(mktemp -d)
python3 mobile/codebuild/source.py "$stage"
(cd "$stage" && zip -qr "$stage.zip" .)
```

For a screen recording, stage a fresh directory with `python3 mobile/codebuild/source.py "$stage" --recording-demo` instead. This builds a non-debuggable **Saans Demo** APK with a synthetic-data banner, demo sign-in hints and screen capture enabled. Its package `org.saans.check.demo` keeps local data separate from the standard app. It still connects to the same backend. Use only synthetic records. Omit the option for standard builds with screen capture blocked.

For a new revision, upload that ZIP to the project's private S3 source location under a new versioned key and select it for the next build. Starting a build with the existing source runs the last uploaded revision.

## Outputs

The job runs the Android unit tests and builds the unsigned APK. The job writes `unsigned.apk` and `manifest.json` beneath its configured output prefix and build UUID. Verify the SHA-256 in the manifest, then sign the APK locally and run `apksigner verify --verbose --print-certs`. Use the matching certificate for an in-place update. The debug certificate is for demo builds only.

The API selects Qwen and MedGemma on the server. The APK never contains their AWS credentials. A successful cloud build still needs a real phone check with the offline speech packs, QR and printer.
