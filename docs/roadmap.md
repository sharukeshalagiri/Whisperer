# Roadmap and known limitations

Whisperer is in beta. This page records what has been verified on which platform, what is known not to work yet, and what is planned. It is the single place for open work; other pages link here.

## Platform status

| Area | Linux x64 (X11) | macOS | Windows |
| --- | --- | --- | --- |
| Desktop build and unit tests | Verified | Built, not run on Apple Silicon hardware | Cross-built and unit tested |
| End-to-end acceptance against the fixture | Verified under Xvfb | Run on an Intel macOS VM | Partial; X11-only checks are skipped |
| Physical microphone, OS permission prompts, shortcuts and insertion | Virtual X11 and a fake microphone only | Not yet verified on physical hardware | Insertion and transforms verified into a separate window with a fake microphone; physical microphone, prompts and shortcuts not yet verified |
| Local mode runtime install and dictation | Verified with the packaged build | Not yet verified | Verified with the packaged build |
| Packaged build in Local mode | Verified under Xvfb: dictation, insertion, transform, meetings, sync and MCP | Not yet verified | Verified: dictation, insertion, transform, meetings and data deletion |
| `apple` and `nvidia` Compose stacks | n/a | Merged Compose file validated only | Merged Compose file validated only |
| Code signing and notarization | n/a | Unsigned | Unsigned |

Linux arm64 is in the dependency lock but has not been installed or run.

## Known issues (to do)

The defects measured in 0.2.0-beta.2 have fixes on main that still need a run on real hardware:

- **#18:** rerun `tools/benchmark` and `repair_sim.py --engine parakeet` on Windows and confirm both paths approach the 2.17% measured without the dropped runs.
- **#19:** confirm the retry removes the empty whisper-base result on Windows; the original failure was not reproduced.
- **#20:** measure first-dictation latency after warm-up.
- **#21:** rerun `tools/drive-desktop.mjs` on Windows.

## Known limitations

### Desktop

- Installers are unsigned. macOS asks for Accessibility again after each rebuild, and in-app installs need signed builds, so updates download through the browser.
- Wayland has no text insertion; dictation is copied to the clipboard instead. X11 insertion requires `xdotool`.
- The Fn (Globe) key and mouse buttons cannot be bound as shortcuts. Press-and-hold shortcuts need Accessibility on macOS and are unavailable on Wayland.
- On Linux the recording pill keeps its hit target active, because Electron cannot forward ignored mouse movement there.
- Spellchecking is off on Linux, because Chromium would download its dictionaries from Google at startup. Windows and macOS use the system spellchecker.
- Automatic transforms after dictation are not implemented; the controls stay disabled and say so. A transform's replacement is pasted only if the same text is still selected, and View changes shows the before and after.
- Scratchpad has no version history yet; its history button stays disabled.
- Dictation history keeps text only. No audio is retained for playback, and there is no in-app feedback on a dictation.
- Dictation languages are limited to the five the contract defines.

### Notetaker and meetings

- Only microphone audio is captured. There is no system audio capture, speaker labelling, folders or calendar automation.
- One recording session holds up to about two hours (25 MB at 24 kbit/s); Whisperer then finishes the meeting and Resume continues it in a new segment. Imported audio is limited to 25 MB and is not split.
- Meeting questions are single turn, with no saved conversation, streaming or citations. The practical context size depends on the configured model.

### Local mode

- Inference runs on the CPU only, and it is serialized: a dictation can wait behind a long meeting segment.
- Only the two pinned catalog models can be used. Model import from disk is not available.
- A model that fails to load is fully re-hashed on the next attempt, which is slow for the 670 MB Parakeet model.
- Model downloads write on the server's event loop and cannot be cancelled without stopping the local server; the next start downloads again.
- If the desktop exits while a transcription runs, the local server may wait for that work before it exits.
- The runtime uses roughly 400 MB of disk on Linux x64 before models, and setup requires 2 GiB free.
- Deleting on-device data vacuums both SQLite databases, but filesystem snapshots, backups and SSD wear levelling can keep older copies outside the app's control. A data-only erase for a remote account is not built; deleting the remote account removes everything.
- The renderer cannot read structured error codes across the context bridge and branches on state and message text.

### Sync

- The newer `updatedAt` wins, using each server's own clock, so a badly skewed clock can let an older edit win (audit E11; equal timestamps now resolve the same way on both sides). There is no field-level merge or conflict copy.
- Meeting audio, local dictation history and snippets are not synced.
- Each snapshot carries everything, with no paging or incremental cursor.
- Sync is covered by API and unit tests, not yet by an end-to-end run against a live remote server.

### MCP

- The endpoint is read-only: no write tools, and no access to notes, dictionary, metrics or audio. It is not offered in Local mode.
- Clients sign in through an interactive browser OAuth flow. Headless clients are untested.
- The gateway must return a complete `chat.completion` body; streaming-only or truncated responses fail.

### Metrics

- `correctedWords` is a word-multiset difference between raw and final text, a proxy rather than an edit distance: reordered words count as corrections and inserted words never do.

## Open audit findings

The November 2026 audit's critical, high and medium findings are fixed, and so are all but these low-severity ones; the ids match the audit report.

### Desktop

- **B2** A transform's selection capture saves and restores plain text only, so images or rich text on the clipboard are lost, and the temporary copy appears in clipboard history. After a paste, only plain text is put back.
- **B3** The paste target is the focused window and process, so a different field or tab in the same window still matches.
- **B11, B13** Builds are unsigned and the bundled API source is outside ASAR integrity; both need signing certificates. The update notice opens the release page in the browser and downloads nothing, so there is no installer for the app to verify (SHA256SUMS is published with each release).
- **E15** Not verified on macOS: unsigned upgrades may lose access to the keychain entry, and the saved session would then be dropped.
- **F1** Not verified: X11 key events use `xdotool key --window` (synthetic events). Tk and Chromium accept them; GTK applications are untested.


## Dependency updates held back

Dependabot pull requests that were closed rather than merged, and why.

- **TypeScript 7 (#2, #30):** typescript-eslint 8.73 supports TypeScript below 6.1 only (`npm ci` fails with ERESOLVE), so TypeScript stays at 6.0.3. Electron 45, Vite 8 and electron-vite 6 from the same group are merged. `@types/node` follows the Node that Electron runs (24), not the newest major.
- **`@types/node` 26:** stays on 24, the Node that Electron 45 runs.
- **glob 7 inside electron-builder:** `@electron/asar` 3.4.1, which electron-builder 26.18 pins, calls glob 7's callback API, so glob cannot be raised to 14.0.6 by an override. The advisory (an absolute `ignore` pattern bypassed when `root` or `cwd` contains glob characters) only affects packaging on the build machine, with this repository's own paths, and nothing in the installed app. It clears when electron-builder moves to `@electron/asar` 4. `tar` in the same tool chain is raised to 8 by an override.
- **cryptography 50 for Intel macOS (#10):** cryptography 49 and later publish no Intel macOS wheel, and Local mode installs with `--no-build`, so the Intel macOS pin stays at `cryptography<49`. Other platforms use cryptography 50. Three Dependabot alerts (X.509 path building and name constraints, PKCS#7 decryption) therefore stay open for that one build; Whisperer verifies TLS through Python's `ssl` module and uses neither the X.509 verifier nor PKCS#7, so they do not reach it. Revisit when an Intel macOS wheel is published or Intel Macs are no longer supported.

## Planned

- **High priority for 0.2.0-beta.3: Parakeet drops passages.** In the [benchmark](benchmarks.md), Parakeet TDT 0.6B v3 left out runs of 11 to 185 words on long audio, which raises its word error rate on the LibriSpeech hour through the dictation path from 1.75% (substitutions and insertions only) to 9.26%, and to 4.51% for a meeting recording. Shorter 30 second windows in `inference.py` halved the dropped words but did not remove them. Tracked in [#18](https://github.com/sharukeshalagiri/Whisperer/issues/18).
- Physical-device verification of capture, permissions, shortcuts and insertion on macOS, Windows and Linux X11, and Apple Silicon runs.
- Local mode installs and packaged-build runs on macOS arm64 and x64, Windows x64 and Linux arm64, with speech timing measurements.
- An upgrade check from each earlier release on every platform. It was not run for 0.2.0-beta.2. Dictation latency and the other Windows performance numbers are in [benchmarks.md](benchmarks.md); other platforms are not measured yet.
- Signed and notarized builds, then in-app updates.
- Wayland insertion through a consented portal or compositor adapter.
- Server-side splitting of large imported audio files.
- Clock-skew detection or logical clocks for sync (E11).
- A data-only erase for remote accounts.
- Scratchpad version history, once desktop storage keeps note revisions.
- A tighter polish prompt for small local models, which sometimes return several options instead of one rewrite.

Contributions toward any of these are welcome; see [CONTRIBUTING.md](../CONTRIBUTING.md).
