# CLAUDE.md - TV box karaoke project

Read `HANDOFF.md` first (state, outstanding tasks, gotchas; the newest state is at the BOTTOM). Tools live in `tools/scripts/`; every script step is logged to `processed.csv` (see `tools/scripts/ledger.py`).

## Project rules (from the user)

1. **Test before you commit and push.** Run the checks that apply and look at the result before `git commit`:
   - plain-Java tests in `karaoke/tests/` (commands are in each file's header) when the code they cover changed;
   - Python scripts: `python -I -m py_compile` and a dry run (`--dry-run`) or a one-song run;
   - app changes: build, install on the box, and check the behaviour on the TV (screenshot / `/api/state`, which needs the pairing cookie), not only that it compiles.
   - changes to storage, the folder picker or the library scan: `python karaoke\release-tests\run_tests.py --ui` (see `karaoke/release-tests/README.md`; the box must be idle: it runs `pm clear` and restores history/queue).
     `--ui` is written for the Android 10 box (its default device; songs in `/sdcard/Karaoke`). Do not point it at the Google TV: its library is in the app's own
     folder, which clearing app data may delete. There use `app_folder_device_test.py --device <ip:port>`.
   Commit and push only when asked ("commit and push"); never push untested work. Say what was tested (and what could not be).
2. **Only copy songs to the TV box that have a lyric file, and only after the lyric file has been processed.**
   "Processed" = `align_folder.py` has given the `.lrc` per-character `<mm:ss.xx>` tags and the quality check (`clean_aligned.py`, which `align_folder.py` calls itself) has run.
   Exception: songs re-timed with `align_whisper_words.py` (the approved method when `align_folder.py` fails) skip `clean_aligned.py` on purpose. Held songs are not pushed.
   Before copying, the song's mp3 must also be loudness-normalized: `python tools\scripts\normalize_karaoke.py` (target -18 LUFS, originals backed up to `D:\ai\Karaoke_pre_normalize`); `make_karaoke.py` now does it automatically for new songs (run `normalize_karaoke.py` for older files). Order: Demucs -> normalize -> align lyrics -> video/crops -> push.
   A song with no `.lrc`, or with an unprocessed (plain) `.lrc`, is not pushed to the box (mp3, lrc or mp4). Push the aligned `.lrc`
   together with the mp3 (and the mp4, if it is a real video). Log each push in `processed.csv`.
3. **Android best practices (top 10) - follow them when changing the app in `karaoke/` and `launcher/`:**
   1. **Never block the main thread.** Disk, network, scans and decoding run on background threads; post results back with `runOnUiThread`/`Handler`.
   2. **Release what you hold.** ExoPlayer, surfaces, the web server, handlers and threads are released/stopped in `onDestroy` (and `Handler` callbacks removed) so nothing leaks or restarts twice.
   3. **Survive lifecycle and process death.** Keep state in files (queue `state.txt`, history, flips), not only in memory; tolerate `onCreate` running again; keep the foreground service for background playback.
   4. **Fail soft.** Catch and log errors around files, parsing and network; a broken song, line or JSON entry must never stop the party (skip it, carry on).
   5. **Small, safe file I/O.** Write to a temp file then rename; ignore `*.part`; tolerate missing/damaged files; check `isFile()`/size before use; keep paths and names UTF-8 safe.
   6. **Design for the TV.** D-pad/remote first (focus, no touch-only actions), readable text at 10 feet, safe margins, no burn-in of static bright content, sleep mode for idle screens.
   7. **Mind the weak hardware** (32-bit ARM, 2 GB-class box, USB 2.0): no large allocations or bitmaps without downsampling, avoid per-frame work, prefer hardware decoding, keep the UI refresh cheap.
   8. **Keep the network surface small.** The phone server is LAN-only, plain HTTP, protected only by the QR pairing token: no secrets, no destructive endpoints beyond the queue, validate every parameter, never expose it to the internet.
   9. **Honour Android limits.** Use scoped permissions correctly, declare services/permissions in the manifest, keep the box (Android 10 / API 29) working, guard APIs newer than the minSdk, and write new code so it will also work under a current targetSdk (scoped storage, foreground-service types), since Play needs a recent target.
   10. **Test and log on a real device.** Use `Log` tags (no secrets/personal data in logs), check `logcat` for crashes/ANRs after every install, and keep unit-testable logic (queue, lrc, history, crops) free of Android classes.

4. **Plan for Google Play.** The app will be published on Google Play once it is production grade. New work should not add
   anything that blocks that (raw /sdcard paths, bundled songs, unlicensed images, new open endpoints); see the Google Play
   section in `HANDOFF.md`.

5. **All code must work on Android 10 (API 29) up to Android 16 (API 36).** The karaoke app has targetSdk 36, the launcher 29. The two test devices are the Android 10 box (API 29, `OLD_BOX_ADDR`; currently unreachable, its check is parked by the user)
   and the main box, `Google_TV` (`GOOGLE_BOX_ADDR`; `adb mdns services` / `tools/scripts/boxscan.py` if it moves). Its Settings say "Android TV OS 16" but it is really
   Android 14 / API 34 (relabelled build, see `google-tv-box.md`), so API 35/36 behaviour changes cannot be tested on any device: say so when a change touches them. Before a change is called done, build it and check it
   on both (or say which one could not be checked and why). Rules of thumb learned so far: size text from the screen (height or dp-scale), never
   raw-px spans or the density alone; guard APIs by `Build.VERSION.SDK_INT`; never assume a system app exists (the Google TV image has no folder
   chooser, so code must fall back, see `useAppFolder()`); never trust reported storage size (`df -h /data`); scripts and tests must take the
   device as a parameter (`--device`), not hard-code an address.

6. **Minimum supported Android is 10 (API 29); nothing older is supported.** `minSdk 29` in `karaoke/app/build.gradle` and
   `launcher/app/build.gradle`. Do not add `SDK_INT < 29` fallbacks, `toPath`/`java.nio` workarounds or other pre-Android-10 code; APIs up to
   API 29 can be called directly, anything newer (30-36) must be guarded by `Build.VERSION.SDK_INT` with a working fallback. `lintDebug` is
   the guardrail (NewApi etc. are fatal): run `lintDebug` in `karaoke/` before calling a change done. Build with
   Gradle 8.11.1 (command in the working notes; 8.7 is too old for the Android Gradle plugin).

7. **Keep `usermanual.md` current.** Any change to what the user sees or does (remote keys, screens, menus, settings, storage / USB behaviour,
   phone page, launcher) updates `usermanual.md` in the same piece of work, before the commit. A hook (`.claude/hooks/manual_reminder.py`, set up in
   `.claude/settings.json`) reminds you once per session when app / launcher sources are edited.

## Working notes

- Box and server addresses are set **only in `.env`** (git-ignored; template `.env.example`): `GOOGLE_BOX_ADDR`, `OLD_BOX_ADDR`, `JELLYFIN_URL`. Scripts read them through `tools/scripts/envfile.py`; do not write addresses into code or current docs.
- `adb` is not on PATH: `D:\ai\KaraokeKingApp\tools\sdk\platform-tools\adb.exe` (main box: `-s <GOOGLE_BOX_ADDR>`). Git Bash needs `MSYS_NO_PATHCONV=1`.
- Build from PowerShell: `JAVA_HOME=C:\Program Files\Java\jdk-20`, `ANDROID_HOME=D:\ai\KaraokeKingApp\tools\sdk`, then in `karaoke/`: `D:\ai\KaraokeKingApp\tools\gradle-8.11.1\bin\gradle.bat assembleDebug` (or `lintDebug`).
- Song, video and audio files are git-ignored. Do not write Java/regex backslashes through bash heredocs; use the Edit/Write tools.
- Do not interrupt a song that is playing on the TV (installing the app restarts it): wait for the song to end or ask.
- Google TV: the library is `<SD card>/Karaoke`, read with "all files access", so it survives an uninstall. Install there with `assembleSideload` (never `assembleDebug`: it cannot read that folder; `adb install -r app/build/outputs/apk/sideload/app-sideload.apk`). The permission lives only in `karaoke/app/src/sideload`, never in `src/main` (Google Play).
- Never uninstall an app whose library is in its own folder (`Android/data/<app>`): Android deletes the songs with it. Update with `adb install -r`.

## Quality standard (from the user, 2026-12-29)

Work as a senior expert: the result should impress an experienced professional, not merely complete the task.
The project rules above win over this section. Its section numbers are separate from project rules 1-7.

### 1-6. How to work

1. **Quality over first pass.** A first working version is a starting point. Aim for correctness, usability, consistency, performance and polish.
2. **Research first.** Understand the goal, the audience, the existing code, constraints and risks. Learn from good references; do not copy them blindly.
3. **Decide independently within scope.** When information is missing, make sensible, maintainable choices and state significant assumptions. Do not invent
   requirements or make consequential changes outside the authorized scope. This is not permission to commit, push or interrupt the TV (see the rules above).
4. **End to end first.** Get the main workflow working before polishing parts. No placeholders, half-finished features or unnecessary complexity.
5. **Iterate on the real result.** Run it, look at what the user will actually see, compare it with the requirements, fix the highest-impact problems, repeat.
6. **Review from four sides.** Function (edge cases, clear errors), design (consistent, polished layout), user experience (intuitive, responsive, accessible,
   works on the relevant devices), technical (maintainable, secure, fast, follows project conventions).

### 7. INDEPENDENT CRITIQUE

Treat the first complete version as a draft. Review it in proportion to risk.

Use a fresh review agent for:

- storage, folder picker, library scan, or anything that deletes or overwrites files
- the phone web server or pairing
- playback, queue or lifecycle changes in the app
- unattended jobs (nightly sync, alignment, push)
- diffs over about 100 lines of code

For everything else (docs, small fixes, log and report wording),
do a self-review of the diff. Do not spawn an agent.

The reviewer is read-only: it must not install, push to a box,
or run anything that changes songs or app data.

Give it the diff, the goal and the project rules. Ask for concrete
failures (input or state -> wrong result), ranked by severity,
not style preferences.

Verify each finding before acting on it. Fix the real ones that are
within scope, report the rest, and do one review round only.

### 8-10. Verify, finish, report

8. **Verify** with the checks that apply: build, tests, end-to-end run, layout, accessibility, error handling, visual inspection. Judge animations and
   interaction by actual behaviour, not only screenshots. Never claim a test passed unless it ran and passed.
9. **Finish** when a professional would call it production quality within the agreed scope. Fix the most important weaknesses; stop at diminishing returns.
10. **Report honestly and briefly:** what was done, important decisions, improvements made, tests run, known limitations, what could not be verified.
    Never hide unresolved problems.
