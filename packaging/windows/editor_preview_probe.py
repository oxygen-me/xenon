"""Development-only Qt Multimedia preview and packaging feasibility probe.

Run from the release venv or bundle separately with PyInstaller. It never
opens Xenon's profile, downloads dependencies, modifies source media, or
exports edits. Optional local fixtures contain only generated test patterns
and calibration tones.
"""

import argparse
from pathlib import Path
import subprocess
import sys


def generate_fixtures(folder: Path, ffmpeg: str) -> None:
    """Generate a short, reproducible local playback matrix."""
    folder.mkdir(parents=True, exist_ok=True)
    if any(folder.iterdir()):
        raise ValueError("Choose a new or empty fixture directory.")

    def render(name, *arguments):
        print(f"Generating {name}", flush=True)
        subprocess.run(
            [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-n",
             *arguments, str(folder / name)],
            check=True,
        )

    base = folder / "01-avc-aac.mp4"
    render(
        base.name,
        "-f", "lavfi", "-i", "testsrc2=size=480x270:rate=30:duration=6",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=6",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-g", "60",
        "-c:a", "aac", "-shortest",
    )
    render(
        "02-two-audio-tracks.mkv",
        "-i", str(base),
        "-f", "lavfi", "-i", "sine=frequency=660:sample_rate=48000:duration=6",
        "-map", "0:v:0", "-map", "0:a:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac",
        "-metadata:s:a:0", "title=440 Hz", "-metadata:s:a:1", "title=660 Hz",
        "-shortest",
    )
    render(
        "03-vp9-opus.webm",
        "-i", str(base), "-c:v", "libvpx-vp9", "-deadline", "realtime",
        "-cpu-used", "5", "-c:a", "libopus",
    )
    render(
        "04-pcm.wav",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=6",
        "-c:a", "pcm_s16le",
    )
    render(
        "05-mp3.mp3",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=6",
        "-c:a", "libmp3lame",
    )
    render(
        "06-variable-frame-rate.mp4",
        "-i", str(base), "-map", "0:v:0", "-map", "0:a:0",
        "-vf", "select='not(mod(n,2))+not(mod(n,5))'",
        "-fps_mode", "vfr", "-c:v", "libx264", "-c:a", "copy",
    )
    render(
        "07-rotation-metadata.mp4",
        "-display_rotation", "90", "-i", str(base), "-map", "0", "-c", "copy",
    )
    with (folder / "08-invalid.mp4").open("xb") as invalid:
        invalid.write(b"Not a media container.\n")
    print(f"Fixtures saved to {folder.resolve()}", flush=True)


def run_preview(initial_file: Path | None) -> int:
    # Keep the fixture generator usable without Qt. These explicit imports
    # also permit ordinary PyInstaller analysis of the actual playback modules.
    import PySide6
    from PySide6.QtCore import QLibraryInfo, QSignalBlocker, QTimer, QUrl, Qt, qVersion
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    from PySide6.QtMultimediaWidgets import QVideoWidget
    from PySide6.QtWidgets import (
        QApplication, QComboBox, QFileDialog, QHBoxLayout, QLabel, QPlainTextEdit,
        QPushButton, QSlider, QVBoxLayout, QWidget,
    )

    class PreviewProbe(QWidget):
        def __init__(self) -> None:
            super().__init__()
            self.setWindowTitle("Xenon — preview feasibility probe")
            self.resize(800, 680)
            self._directory = str(Path.home())
            self._frame_count = 0
            self._frame_time = None

            self._player = QMediaPlayer(self)
            self._audio = QAudioOutput(self)
            self._audio.setVolume(0.15)
            self._player.setAudioOutput(self._audio)

            self._source = QLabel("No local file loaded")
            self._source.setTextFormat(Qt.TextFormat.PlainText)
            self._source.setWordWrap(True)
            self._video = QVideoWidget()
            self._video.setMinimumSize(360, 240)
            self._player.setVideoOutput(self._video)
            self._position = QLabel("0.000 / 0.000 s")
            self._scrubber = QSlider(Qt.Orientation.Horizontal)
            self._scrubber.setRange(0, 10000)
            self._scrubber.setAccessibleName("Playback position")

            self._open = QPushButton("Open local file…")
            self._release = QPushButton("Release file")
            self._play = QPushButton("Play")
            self._stop = QPushButton("Stop")
            self._audio_tracks = QComboBox()
            self._audio_tracks.setAccessibleName("Active audio track")
            self._status = QLabel()
            self._status.setWordWrap(True)
            self._status.setTextFormat(Qt.TextFormat.PlainText)
            self._frames = QLabel()
            self._log = QPlainTextEdit()
            self._log.setReadOnly(True)
            self._log.setMaximumBlockCount(150)
            self._log.setFixedHeight(125)

            layout = QVBoxLayout(self)
            row = QHBoxLayout()
            for button in (self._open, self._release):
                row.addWidget(button)
            row.addStretch()
            layout.addLayout(row)
            layout.addWidget(self._source)
            layout.addWidget(self._video, 1)
            layout.addWidget(self._position)
            layout.addWidget(self._scrubber)
            controls = QHBoxLayout()
            controls.addWidget(self._play)
            controls.addWidget(self._stop)
            controls.addStretch()
            controls.addWidget(QLabel("Audio track"))
            controls.addWidget(self._audio_tracks)
            layout.addLayout(controls)
            layout.addWidget(self._status)
            layout.addWidget(self._frames)
            layout.addWidget(self._log)

            self._open.clicked.connect(self._choose)
            self._release.clicked.connect(self._clear)
            self._play.clicked.connect(self._toggle)
            self._stop.clicked.connect(self._player.stop)
            self._scrubber.valueChanged.connect(self._slider_changed)
            self._scrubber.sliderReleased.connect(self._seek)
            self._audio_tracks.activated.connect(self._activate_audio)
            self._player.positionChanged.connect(self._sync_position)
            self._player.durationChanged.connect(self._sync_position)
            self._player.seekableChanged.connect(self._sync_controls)
            self._player.playbackStateChanged.connect(self._sync_controls)
            self._player.mediaStatusChanged.connect(self._media_status)
            self._player.errorOccurred.connect(self._error)
            self._player.tracksChanged.connect(self._sync_tracks)
            self._player.activeTracksChanged.connect(self._sync_tracks)
            self._video.videoSink().videoFrameChanged.connect(self._on_frame)
            self._timer = QTimer(self)
            self._timer.setInterval(250)
            self._timer.timeout.connect(self._sync_controls)
            self._timer.start()
            self._append(f"PySide6 {PySide6.__version__}; Qt {qVersion()}; "
                         f"{'frozen' if getattr(sys, 'frozen', False) else 'source'}")
            self._append("Qt plugins: " + QLibraryInfo.path(QLibraryInfo.LibraryPath.PluginsPath))
            self._sync_controls()
            self._sync_tracks()

        def _append(self, message: str) -> None:
            self._log.appendPlainText(message)

        def _choose(self) -> None:
            filename, _ = QFileDialog.getOpenFileName(self, "Choose local media", self._directory)
            if filename:
                self.load(Path(filename))

        def load(self, path: Path) -> None:
            try:
                path = path.resolve(strict=True)
                if not path.is_file():
                    raise OSError("Not a regular file.")
            except (OSError, RuntimeError) as error:
                self._append(f"Cannot open local file: {error}")
                return
            self._clear()
            self._directory = str(path.parent)
            self._source.setText(str(path))
            self._append(f"Opening {path.name}")
            self._player.setSource(QUrl.fromLocalFile(str(path)))
            self._sync_controls()

        def _clear(self) -> None:
            self._player.stop()
            self._player.setSource(QUrl())
            self._frame_count = 0
            self._frame_time = None
            self._source.setText("No local file loaded")
            self._sync_position()
            self._sync_tracks()
            self._sync_controls()

        def _toggle(self) -> None:
            if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self._player.pause()
            else:
                if self._player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia:
                    self._player.setPosition(0)
                self._player.play()

        def _media_status(self, status) -> None:
            self._append(f"Media status: {status.name}")
            self._sync_controls()

        def _error(self, error, message: str) -> None:
            self._append(f"Error: {error.name}: {message}")
            self._sync_controls()

        def _on_frame(self, frame) -> None:
            if frame.isValid():
                self._frame_count += 1
                self._frame_time = frame.startTime()

        def _activate_audio(self, index: int) -> None:
            track = self._audio_tracks.itemData(index)
            if isinstance(track, int):
                self._player.setActiveAudioTrack(track)
                self._append(f"Selected audio track {track + 1}")

        def _sync_tracks(self) -> None:
            tracks = self._player.audioTracks()
            with QSignalBlocker(self._audio_tracks):
                self._audio_tracks.clear()
                for index in range(len(tracks)):
                    self._audio_tracks.addItem(f"Track {index + 1}", index)
                self._audio_tracks.setCurrentIndex(self._player.activeAudioTrack())
            self._audio_tracks.setEnabled(len(tracks) > 1)

        def _sync_controls(self) -> None:
            player = self._player
            state = player.playbackState()
            status = player.mediaStatus()
            playing = state == QMediaPlayer.PlaybackState.PlayingState
            has_source = not player.source().isEmpty()
            can_play = has_source and status not in (
                QMediaPlayer.MediaStatus.NoMedia,
                QMediaPlayer.MediaStatus.InvalidMedia,
                QMediaPlayer.MediaStatus.LoadingMedia,
            )
            self._release.setEnabled(has_source)
            self._play.setEnabled(can_play or playing)
            self._play.setText("Pause" if playing else "Play")
            self._stop.setEnabled(has_source)
            self._scrubber.setEnabled(player.isSeekable() and player.duration() > 0)
            self._status.setText(
                f"{status.name} · {state.name} · "
                f"Seekable: {'yes' if player.isSeekable() else 'no'} · "
                f"Video: {len(player.videoTracks())} · Audio: {len(player.audioTracks())}"
            )
            frame_time = (f"{self._frame_time / 1000000:.3f} s"
                          if self._frame_time is not None and self._frame_time >= 0 else "—")
            self._frames.setText(f"Decoded frames: {self._frame_count} · Last frame PTS: {frame_time}")

        def _sync_position(self) -> None:
            if self._scrubber.isSliderDown():
                return
            position = self._player.position()
            duration = self._player.duration()
            with QSignalBlocker(self._scrubber):
                self._scrubber.setValue(round(position * 10000 / duration) if duration else 0)
            self._position.setText(f"{position / 1000:.3f} / {duration / 1000:.3f} s")

        def _slider_changed(self, value: int) -> None:
            duration = self._player.duration()
            position = round(duration * value / 10000)
            self._position.setText(f"{position / 1000:.3f} / {duration / 1000:.3f} s")
            # Keyboard movement also seeks. While dragging wait for release.
            if not self._scrubber.isSliderDown():
                self._seek()

        def _seek(self) -> None:
            if self._player.isSeekable() and self._player.duration() > 0:
                target = round(self._player.duration() * self._scrubber.value() / 10000)
                self._player.setPosition(target)
                self._append(f"Seek requested: {target / 1000:.3f} s")

        def closeEvent(self, event) -> None:
            self._timer.stop()
            self._clear()
            super().closeEvent(event)

    app = QApplication([])
    window = PreviewProbe()
    window.show()
    if initial_file is not None:
        QTimer.singleShot(0, lambda: window.load(initial_file))
    return app.exec()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", nargs="?", type=Path, help="Optional initial local file")
    parser.add_argument("--fixtures", type=Path, help="Generate test files in a new/empty directory")
    parser.add_argument("--ffmpeg", default="ffmpeg", help="Local FFmpeg executable used only by --fixtures")
    args = parser.parse_args()
    if args.fixtures is not None:
        try:
            generate_fixtures(args.fixtures, args.ffmpeg)
        except (OSError, ValueError, subprocess.CalledProcessError) as error:
            parser.exit(1, f"Fixture generation failed: {error}\n")
        return 0
    return run_preview(args.file)


if __name__ == "__main__":
    raise SystemExit(main())
