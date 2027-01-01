# Xenon 1.2.0 — preview feasibility probe

Status: full pass reported by the maintainer. The integrated application
bundle still needs native playback and distribution review.

This is a development-only test, not an Edit workspace or release build.
It uses the pinned PySide6 installation and only local media. It does not
load Xenon's profile, install tools, modify source files, or start exports.

## Generate test files

From the repository root in the usual Windows virtual environment:

```powershell
python packaging/windows/editor_preview_probe.py --fixtures build/editor-preview-fixtures
```

This requires a recent local FFmpeg build with the AVC, AAC, VP9, Opus and MP3
encoders. If FFmpeg is not on PATH, add
`--ffmpeg "C:\path\to\ffmpeg.exe"` with the actual local executable path.
Choose a new or empty fixture directory. The generator refuses an occupied
directory and does not ask FFmpeg to overwrite anything. All clips contain
generated test patterns or short calibration tones, not downloaded content.

| File | Test |
| --- | --- |
| 01-avc-aac.mp4 | Common video with audio |
| 02-two-audio-tracks.mkv | Two distinct audio tracks; switch track while playing |
| 03-vp9-opus.webm | Different video and audio codecs |
| 04-pcm.wav | Audio-only PCM |
| 05-mp3.mp3 | Audio-only compressed |
| 06-variable-frame-rate.mp4 | Irregular video frame presentation intervals |
| 07-rotation-metadata.mp4 | Portrait display via a 90° rotation tag |
| 08-invalid.mp4 | Expected load/decode failure |

The expected valid clips are approximately six seconds long. Fixture
generation was verified with local FFmpeg/FFprobe 7.1.6, including both
audio tracks, two distinct VFR frame spacings, the 90° rotation metadata,
and rejection of the invalid file. This verifies the fixtures, **not Qt
playback or Windows deployment**.

## Run as source

```powershell
python packaging/windows/editor_preview_probe.py build/editor-preview-fixtures/01-avc-aac.mp4
```

Open the remaining files using the probe's picker. For each valid file:

- Load; confirm the reported duration, seekability, visible video when
  applicable and audible calibration tone. Audio-only files have no picture.
- Play, pause, seek in both directions (including while paused), resume and
  stop. Position and decoded-frame diagnostics are observability aids,
  not evidence of frame-accurate export.
- Check the MKV's alternate audio track, VFR playback and rotated clip.
- Switch sources repeatedly, including while playing or loading; confirm
  no previous media continues playing and no UI lock or crash occurs.
- Open the intentionally invalid file; an explicit load error is expected.
  Open a valid file afterwards to verify recovery.
- Click **Release file**, then rename a disposable fixture and rename it
  back in Explorer. Check that closing the probe also releases the file.

Report any unsupported codec/container, failed seek, incorrect orientation,
audio device issue or locked file. No need to test outside this initial matrix
until the gate passes.

## Check a frozen probe

In the same release venv, with the existing PyInstaller release dependency:

```powershell
python -m PyInstaller --onedir --name xenon-preview-probe --distpath dist/preview-probe --workpath build/preview-probe --specpath build/preview-probe packaging/windows/editor_preview_probe.py
.\dist\preview-probe\xenon-preview-probe\xenon-preview-probe.exe
```

Repeat playback and seek using the frozen probe. Copy its full one-folder
bundle (not just the executable) to a clean Windows client if available.
The diagnostic uses the ordinary PyInstaller analysis hooks: do not add
arbitrary libraries to PATH, force another playback backend or copy random
DLLs if a codec fails. Collect the probe log and console output first.

Inspect the actual frozen folder and PyInstaller analysis for Qt Multimedia
modules, the multimedia backend plugins and the backend's native codec
libraries. Qt Multimedia's FFmpeg backend may need shared FFmpeg libraries
independent of Xenon's managed ffmpeg.exe. Record the actual bundled
versions and dependencies; do not assume the probe or the application has
a particular backend active solely because it has an FFmpeg executable.

References for the native-dependency review:

- [Qt Multimedia building notes](https://doc.qt.io/qt-6/qtmultimedia-building-from-source.html)
- [QMediaPlayer documentation](https://doc.qt.io/qtforpython-6/PySide6/QtMultimedia/QMediaPlayer.html)
- [Existing third-party distribution review](../../../packaging/windows/THIRD_PARTY_REVIEW.md)

The probe is deliberately not added to the main application spec or
installer. A real Xenon bundle containing the eventual Edit workspace must
still pass the playback matrix and actual wheel/binary/license review before
release. No production playback or export support is claimed by this probe.
