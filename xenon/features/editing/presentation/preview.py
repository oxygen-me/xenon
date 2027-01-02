"""Local Qt Multimedia playback, isolated from authoritative edit timing."""

from dataclasses import replace

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
from PySide6.QtMultimediaWidgets import QVideoWidget
from PySide6.QtWidgets import QLabel, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget

from xenon.gui.icons import set_themed_icon
from xenon.gui.components.workspace_page import workspace_label
from xenon.gui.theme.tokens import Spacing


class MediaPreview(QWidget):
    """Each loaded source owns its player, audio output and video surface."""

    changed = Signal()
    position_changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._player = None
        self._video = None
        self._audio = None
        self._volume = 25
        self._source = None
        self._error = ""
        self._gap = False
        self._independent = False
        self._independent_audio = None
        self._preferred_audio_track = 0
        self._pending_audio_track = None
        self.setProperty("workspacePanel", True)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumHeight(150)

        self._stack = QStackedWidget(self)
        placeholder = QWidget()
        layout = QVBoxLayout(placeholder)
        layout.setSpacing(Spacing.SM)
        layout.addStretch()
        self._icon = QLabel()
        self._icon.setFixedSize(48, 48)
        layout.addWidget(self._icon, alignment=Qt.AlignmentFlag.AlignCenter)
        self._label = workspace_label("Open a local media file", "subheading")
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._label)
        layout.addStretch()
        self._stack.addWidget(placeholder)
        self._placeholder = placeholder
        self._gap_surface = QWidget()
        self._gap_surface.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._gap_surface.setStyleSheet("background-color: #000000;")
        self._gap_surface.setAccessibleName("Empty timeline interval")
        self._stack.addWidget(self._gap_surface)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(Spacing.XS, Spacing.XS, Spacing.XS, Spacing.XS)
        outer.addWidget(self._stack)
        self._show_placeholder("Open a local media file", "video")

    def _show_placeholder(self, message, icon):
        self._label.setText(message)
        set_themed_icon(self._icon, icon, size=48)
        self._stack.setCurrentWidget(self._placeholder)

    @property
    def playing(self):
        return (self._player is not None and
                self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState)

    @property
    def position_ms(self):
        return self._player.position() if self._player is not None else 0

    @property
    def duration_ms(self):
        return self._player.duration() if self._player is not None else 0

    @property
    def at_end(self):
        return (self._player is not None
                and self._player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia)

    @property
    def can_play(self):
        return self._player is not None and not self._error and self._player.mediaStatus() in (
            QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferingMedia,
            QMediaPlayer.MediaStatus.BufferedMedia, QMediaPlayer.MediaStatus.StalledMedia,
            QMediaPlayer.MediaStatus.EndOfMedia,
        )

    @property
    def can_seek(self):
        return self.can_play and self._player.isSeekable() and self._player.duration() > 0

    @property
    def status(self):
        if self._error:
            return f"Preview unavailable: {self._error}"
        if self._player is None:
            return ""
        if self._player.mediaStatus() == QMediaPlayer.MediaStatus.LoadingMedia:
            return "Loading preview…"
        if self._player.mediaStatus() == QMediaPlayer.MediaStatus.InvalidMedia:
            return "Preview unavailable for this file."
        if self.can_play and not self.can_seek:
            return "This preview does not support seeking."
        return ""

    @property
    def has_error(self):
        return bool(self._error) or (
            self._player is not None and
            self._player.mediaStatus() == QMediaPlayer.MediaStatus.InvalidMedia
        )

    @property
    def audio_track_count(self):
        if self._independent:
            return self._independent_audio.audio_track_count if self._independent_audio is not None else 0
        return len(self._player.audioTracks()) if self._player is not None else 0

    @property
    def active_audio_track(self):
        if self._independent:
            return self._independent_audio.active_audio_track if self._independent_audio is not None else -1
        return self._player.activeAudioTrack() if self._player is not None else -1

    def _apply_volume(self):
        if self._audio is not None:
            self._audio.setVolume(0.0 if self._gap or self._independent else self._volume / 100)

    def begin_independent(self, *, audio_required):
        """Use this player only for video and lazily load a second audio endpoint."""
        if not self._independent:
            self._preferred_audio_track = max(0, self.active_audio_track)
            self._independent = True
            self._apply_volume()
            self.pause()
        if audio_required and self._independent_audio is None and self._source is not None:
            audio = MediaPreview(self)
            audio.hide()
            self._independent_audio = audio
            self._pending_audio_track = self._preferred_audio_track
            audio.set_volume(self._volume)

            def changed():
                if self._independent_audio is audio:
                    requested = self._pending_audio_track
                    if requested is not None and 0 <= requested < audio.audio_track_count:
                        # Clear before entering Qt: activeTracksChanged can
                        # be synchronous, or the backend may refuse a track.
                        self._pending_audio_track = None
                        if audio.active_audio_track != requested:
                            audio.set_audio_track(requested)
                    self.changed.emit()

            audio.changed.connect(changed)
            try:
                audio.load(replace(self._source, video_track=None))
            except Exception as error:
                audio.release()
                audio._error = str(error) or "Unable to load independent audio."
            audio.set_gap_preview(True)
        elif not audio_required and self._independent_audio is not None:
            self._retire_independent_audio()
        return self._independent_audio

    def _retire_independent_audio(self):
        audio, self._independent_audio = self._independent_audio, None
        self._pending_audio_track = None
        if audio is not None:
            audio.release()
            audio.deleteLater()

    def end_independent(self):
        if not self._independent:
            return
        self.pause()
        self._retire_independent_audio()
        self._independent = False
        if self._player is not None and 0 <= self._preferred_audio_track < self.audio_track_count:
            self._player.setActiveAudioTrack(self._preferred_audio_track)
        self._apply_volume()

    def load(self, source):
        self.release()
        self._source = source
        player = QMediaPlayer(self)
        self._player = player
        self._audio = QAudioOutput(player)
        self._apply_volume()
        player.setAudioOutput(self._audio)

        if source.video_track is not None:
            video = QVideoWidget(self._stack)
            video.setStyleSheet("background-color: #000000;")
            video.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
            self._video = video
            self._stack.addWidget(video)
            self._stack.setCurrentWidget(video)
            player.setVideoOutput(video)
        else:
            self._show_placeholder("Audio preview", "audio")

        # Ignore signals from retired players, including already queued signals.
        def changed(*args):
            if self._player is player:
                self._sync()

        def position_changed(position):
            if self._player is player:
                self.position_changed.emit(position)

        def error_occurred(error, message):
            if self._player is player and error != QMediaPlayer.Error.NoError:
                self._error = message or "The playback backend could not open the file."
                self._sync()

        for signal in (player.mediaStatusChanged, player.durationChanged,
                       player.seekableChanged, player.playbackStateChanged,
                       player.tracksChanged, player.activeTracksChanged):
            signal.connect(changed)
        player.positionChanged.connect(position_changed)
        player.errorOccurred.connect(error_occurred)
        player.setSource(QUrl.fromLocalFile(str(source.path)))
        self._sync()

    def _sync(self):
        if self._gap:
            self._stack.setCurrentWidget(self._gap_surface)
        elif self.has_error:
            self._show_placeholder("Preview unavailable", "video")
        self.changed.emit()

    def set_gap_preview(self, active: bool):
        """Show a blank interval without retiring the already loaded player."""
        self._gap = active
        self._apply_volume()
        if active:
            self.pause()
            self._stack.setCurrentWidget(self._gap_surface)
        elif self.has_error:
            self._show_placeholder("Preview unavailable", "video")
        elif self._video is not None:
            self._stack.setCurrentWidget(self._video)
        elif self._source is not None:
            # Audio-only media has no visual content. Keep the screen black
            # without treating the audio interval as a muted gap.
            self._stack.setCurrentWidget(self._gap_surface)
        else:
            self._show_placeholder("Open a local media file", "video")

    def toggle_playback(self):
        if self.playing:
            self.pause()
        elif self.can_play:
            if self._player.mediaStatus() == QMediaPlayer.MediaStatus.EndOfMedia:
                self._player.setPosition(0)
            self._player.play()

    def start_playback(self):
        """Start at the currently requested position without an explicit rewind."""
        if self.can_play:
            self._player.play()

    def pause(self):
        if self.playing:
            self._player.pause()

    def seek(self, position_ms):
        if self.can_seek:
            self._player.setPosition(max(0, min(position_ms, self._player.duration())))

    def set_volume(self, value):
        self._volume = max(0, min(100, value))
        self._apply_volume()
        if self._independent_audio is not None:
            self._independent_audio.set_volume(self._volume)

    def set_audio_track(self, index):
        if self._independent:
            if self._independent_audio is not None and 0 <= index < self.audio_track_count:
                self._preferred_audio_track = index
                self._pending_audio_track = None
                self._independent_audio.set_audio_track(index)
        elif self._player is not None and 0 <= index < self.audio_track_count:
            self._player.setActiveAudioTrack(index)

    def release(self):
        # Retire first, then disconnect the native rendering/audio endpoints and
        # clear the URL. The old player's callbacks cannot affect the new source.
        player, video = self._player, self._video
        self._player = self._video = self._audio = self._source = None
        self._retire_independent_audio()
        self._independent = False
        self._preferred_audio_track = 0
        self._error = ""
        self._gap = False
        if player is not None:
            player.stop()
            player.setVideoOutput(None)
            player.setAudioOutput(None)
            player.setSource(QUrl())
            player.deleteLater()
        if video is not None:
            self._stack.removeWidget(video)
            video.hide()
            video.deleteLater()
        self._show_placeholder("Open a local media file", "video")
        self.changed.emit()
