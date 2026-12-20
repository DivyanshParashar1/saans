# Saans · साँस for Android

The Kotlin and Jetpack Compose client targets Android 12 or newer. It uses the production API Gateway and public Cognito app client in Sydney. Use synthetic data only during verification. The mobile source has not yet been verified on a phone. The Bedrock chat model is configured on the server. The app displays only verified model slips and omits family playback, printing and QR access if the slip fails validation.

## Connectivity

| Task | On the phone | Needs the API |
|---|---|---|
| Sign-in and patient lookup | Language selection and input | Cognito, worker profile, search, registration, consent and visit creation |
| Saans Didi | Native speech recognition, text entry and native voice playback | Each conversational turn, suggestion decision and optional cloud voice service |
| Exam | Countdown, measurements, signs, review and encrypted draft | Sync and protocol assessment |
| Result | Hindi or English display, native readout, QR encoding and A4 print layout | Receiving the result, Polly readout, refreshing links and closing the visit |
| Follow-up and medical officer | Record selection and review form | Due list, board, receipt, outcomes and review |

The nurse sees five stages from child search to result. The status strip reports Android's validated internet connection separately from saved answers awaiting sync. Online does not guarantee API availability. Use **Sync and assess** on Review to send pending answers.

Tap Speak to begin hands-free turns. Android listens again after Didi finishes. During hands-free playback, Android tries to listen for distinct speech and interrupt Didi. Echo suppression may ignore short or overlapping phrases. If the device cannot listen during playback, tap Interrupt and speak to cut her off. The client sends the event ID and the last spoken range offset, which is zero if the TTS engine provides no ranges. On-device recognition and an installed offline voice must support hi-IN or en-IN. Use the text box when speech is unavailable. Only final transcripts are submitted. Native mode is the default. The family QR page may separately contain Polly audio.

Open **Voice settings** using the gear in the top bar. Two independent switches are saved on the device. Both start off on a new installation. An earlier combined cloud preference carries over to both switches.

- **Speech recognition · Gnani** sends a short WAV after a pause to Saans for Gnani transcription. With this switch off, Android recognizes speech locally and sends the final transcript. Typed replies skip transcription.
- **Read aloud · Amazon Polly** requests cloud playback for Didi, replay, registration text and family instructions. With this switch off, Android reads the selected language using the installed voice.

Get permission before using cloud services. Use only synthetic data for the demo. If a voice service fails, the app displays the error and keeps the selected provider. Tap **Interrupt and speak** to cut playback short. Automatic interruption requires native recognition. Stop or leave the screen to cancel an unfinished recording.

On the nurse home screen, **New family** goes straight to the editable phone and caregiver form. A typed number carries over. Use **Add child to this family** after searching if the caregiver already exists.

Tap an exam illustration for a larger view and step-by-step guidance in the selected language. The illustrations work offline and cannot set an answer. The breath counter hides the guide while timing. The prompts are reminders for trained staff, who should follow local protocols and the device manufacturer's instructions. Sources include the WHO [IMCI handbook](https://iris.who.int/handle/10665/42939), [oxygen therapy for children](https://iris.who.int/handle/10665/204584), [child growth assessment](https://iris.who.int/handle/10665/43601) and [NHS guidance on taking a child's temperature](https://www.nhs.uk/baby/health/how-to-take-your-babys-temperature/).

**Show to mother** uses the selected language for verified family instructions, read-aloud, the QR link and the family section on the printout. Changing language stops ongoing playback. An older record may have only Hindi instructions. If the visit is still open, use **Regenerate slip** to request both languages.

Registration uses encrypted retry identifiers for identical submissions. If the process dies during registration the form needs re-entry. The app keeps pending exam answers for comparison when another device finishes a visit. Nurses can keep the draft and sign out or explicitly discard it after review. The saved server result remains unchanged.

After five minutes without input or one minute away from the app, the screen locks and a fresh sign-in is required. Sign-in needs a network connection. The phone saves unsent Didi text after a short pause and flushes it on sign-out. If an encrypted draft is unreadable, the owner can retry or sign out without deleting it. Discarding it permanently removes any unsynced data.

Each worker has one encrypted draft under an Android Keystore key. Sign back in as the same worker to resume after process death. Saved answers survive an interrupted sync. A change made on both devices requires review. Discarding a phone draft does not erase the server record. The history screen lists the five most recent visits. On Result, Android Back offers a return to search that keeps the assessed visit open on the server. Reopen it from the child's recent history. Only **Finish visit** requests closure.

## Release sequence

The [Android releases](../apks/) include two signed APKs. The phone installer verifies the checksum of `Saans-1.0-release.apk` and installs the production package. For a recordable demo with synthetic data, install `Saans-1.0-Demo-Recording.apk` separately. Both apps can coexist on one phone. The Gradle commands below are for development.

1. Deploy the updated data, guardrail and API stacks in that order using [the infrastructure runbook](../infra/README.md). Verify all three stream mappings. Do not reseed existing tables. Confirm the consent checks and version conflict responses before distributing the phone client.
2. Use JDK 17, Android SDK 35 and build tools 35.0.0. The bootstrap script pins Gradle 8.14.3. Gradle resolves ZXing Core 3.5.3 for local QR encoding. The public [demo sign-in details](../README.md#demo-sign-in) appear on screen. Use only synthetic data.
3. For a future device check, run the commands below from this directory. The optional debug-only Gradle property `-PdemoCapture` creates a separate package with a visible synthetic-data banner and permits recording. The standard application blocks screenshots. Never record patient data.
4. Verify the physical phone checklist and live model evaluation before distribution. Configure a private release signing key outside this repository and distribute a signed release only after review. Rotate previously documented demo PINs. Review privacy, consent, clinical use and device management with the responsible organization.

```sh
./gradlew :app:lintDebug :app:assembleDebug
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

## Physical phone acceptance checklist

- [ ] Sign in as the demo nurse 9811111111. Search 9833333333, confirm Kavita and choose Diya. Verify the selected name and age at each step.
- [ ] Try Hindi and English. Deny microphone permission, type an answer, retry speech with permission, interrupt a reply, and check for speaker feedback or duplicated messages. Confirm or dismiss the quoted suggestions.
- [ ] Check all four recognition and playback combinations. Restart the app and confirm the settings persist. Test replay and family playback in each language. Interrupt a read-back and verify a short answer cannot silently confirm it.
- [ ] Use the synthetic Diya case from [the API replay](../backend/tests/api/test_android_workflow.py). Start a full minute of counting. Background the app midway and confirm it rejects the partial count. Start again. The fixture uses 56 breaths, 93% SpO₂, 38.4 °C, 7.4 kg, four days of cough and reported fits.
- [ ] Let a Hindi read-back finish and answer “हाँ” by voice. Check that only that finding is saved. Interrupt the next read-back, type “हाँ”, then verify it stays pending. Confirm or dismiss the individual suggestion manually. Repeat after backgrounding the phone.
- [ ] Open Exit while counting breaths, then stay. Verify the partial count is rejected. Try 101% oxygen saturation and zero weight, then correct the fields.
- [ ] With hands-free mode on, speak over Didi. Verify no confirmation is sent for a cut-off question. Manually decide a pending fact and check that the old question cannot be replayed.
- [ ] Finish a synthetic visit on a second device while edits remain offline. Check that the first phone preserves both copies for comparison, including after sign-out and login.
- [ ] Disconnect during the exam. Save answers, reopen the app and sign back in when online. Leave an observation blank and check that review highlights it and blocks submission. Correct it and retry an interrupted sync. Verify that another worker’s draft never appears.
- [ ] Check both languages and large text on a small screen. Verify the five stage labels, visible microphone and text entry, individual pending confirmations and expandable reviewed findings.
- [ ] Turn off data and Wi-Fi during the exam. Check that the strip reports offline and counts saved answers. Reconnect and verify the pending count remains until the server acknowledges each answer.
- [ ] On Result check that warnings appear above the localized explanation. Press Android Back, choose Stay, then try Return to search. Reopen the child's history and verify the visit is still assessed.
- [ ] Check the returned REFER_NOW class and fired rules. Play the family text, scan the QR from another phone, verify the page contains no identifiers, and inspect the Hindi print preview. Check the missing-link fallback. Finish the visit.
- [ ] Sign in as 9822222222. Match the visit by reference and date. Confirm arrival and record a simulated diagnosis and disposition. Sign back in as the nurse and check the updated history.
- [ ] Register a new synthetic sibling. Check that optional consents start unchecked and cannot carry over from another child. Change the optional consent and verify the current training copy is excluded. For a separate case with a due follow-up, record an outcome once and refresh the list.

- [ ] Type an unsent Didi reply. Sign out and back in as the same worker. Repeat after five idle minutes and after one minute in another app.
- [ ] For a synthetic visit with no referral destination, check the unsent warning on the nurse screen, spoken family instructions and printed slip.
- [ ] Verify the board retrieves a single handover on selection and refreshes the arrival and review counts after saving.

## Evidence and remaining limits

The local JVM suite in `app/src/test` exercises exam question selection, offline conflict handling and inactivity deadlines without a phone. Run it with `./gradlew :app:testDebugUnitTest` on an Android development workstation.

The [local regression report](../backend/eval/results.md) uses a fake model and simulated nurse completion. The real Lambda handler and rules are exercised by the local API replay with mocked services. These checks do not measure Android recognition accuracy, live endpoint latency or clinical outcomes. Server-side training exclusion needs the updated deployment. The data lake is versioned, so deleting the active object is separate from historical version retention.

## District analytics

Sign in as a medical officer and select **District analytics** above the referral board. Switch between 7 and 30 days, expand daily counts, and compare visits with the preceding period. The report includes the current day in India. The village panel hides groups with fewer than five distinct children. The two-child demo family alone cannot produce a named village. The [report contract](../docs/API.md#district-analytics) explains the scope and counts.

The dashboard needs the new data and API stacks. Test it with a synthetic district, then confirm that nurse access is denied, separate districts never overlap, and no visit identifiers reach the app's report.
