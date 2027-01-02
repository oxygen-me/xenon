"""Player retirement and preview-only state with mocked native endpoints."""

from enum import IntEnum
from types import SimpleNamespace

from PySide6.QtCore import QObject, QUrl, Signal
from PySide6.QtWidgets import QWidget

from xenon.features.editing.presentation import preview as module


class FakeAudio(QObject):
    def __init__(self, parent):
        super().__init__(parent)
        self.volume = None

    def setVolume(self, value):
        self.volume = value


class FakePlayer(QObject):
    class Error(IntEnum):
        NoError = 0
        ResourceError = 1

    class MediaStatus(IntEnum):
        NoMedia = 0
        LoadingMedia = 1
        LoadedMedia = 2
        BufferingMedia = 3
        BufferedMedia = 4
        StalledMedia = 5
        EndOfMedia = 6
        InvalidMedia = 7

    class PlaybackState(IntEnum):
        StoppedState = 0
        PlayingState = 1
        PausedState = 2

    mediaStatusChanged = Signal(object)
    durationChanged = Signal(object)
    seekableChanged = Signal(bool)
    playbackStateChanged = Signal(object)
    tracksChanged = Signal()
    activeTracksChanged = Signal()
    positionChanged = Signal(object)
    errorOccurred = Signal(object, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.url = QUrl()
        self.audio = self.video = None
        self.status = self.MediaStatus.NoMedia
        self.state = self.PlaybackState.StoppedState
        self._position = 0
        self.track = 0

    def setAudioOutput(self, output):
        self.audio = output

    def setVideoOutput(self, output):
        self.video = output

    def setSource(self, url):
        self.url = url
        self.status = self.MediaStatus.NoMedia if url.isEmpty() else self.MediaStatus.LoadedMedia
        self.mediaStatusChanged.emit(self.status)

    def mediaStatus(self):
        return self.status

    def playbackState(self):
        return self.state

    def duration(self):
        return 6000

    def position(self):
        return self._position

    def isSeekable(self):
        return True

    def audioTracks(self):
        return [{}, {}]

    def activeAudioTrack(self):
        return self.track

    def setActiveAudioTrack(self, index):
        self.track = index
        self.activeTracksChanged.emit()

    def setPosition(self, position):
        self._position = position
        self.positionChanged.emit(position)

    def play(self):
        self.state = self.PlaybackState.PlayingState
        self.playbackStateChanged.emit(self.state)

    def pause(self):
        self.state = self.PlaybackState.PausedState
        self.playbackStateChanged.emit(self.state)

    def stop(self):
        self.state = self.PlaybackState.StoppedState
        self.playbackStateChanged.emit(self.state)


def test_preview_releases_and_ignores_retired_player(qtbot, tmp_path, monkeypatch):
    monkeypatch.setattr(module, "QMediaPlayer", FakePlayer)
    monkeypatch.setattr(module, "QAudioOutput", FakeAudio)
    monkeypatch.setattr(module, "QVideoWidget", QWidget)
    preview = module.MediaPreview()
    qtbot.addWidget(preview)
    positions = []
    preview.position_changed.connect(positions.append)
    first = SimpleNamespace(path=tmp_path / "first.mkv", video_track=object())
    preview.load(first)
    old = preview._player
    assert not old.url.isEmpty()
    assert old.video is not None
    preview.set_audio_track(1)
    preview.set_volume(40)
    assert old.track == 1 and old.audio.volume == 0.4
    preview.toggle_playback()
    assert preview.playing
    preview.seek(7000)
    assert positions == [6000]
    assert preview.position_ms == preview.duration_ms == 6000
    assert not preview.at_end
    preview.set_gap_preview(True)
    assert preview._stack.currentWidget() is preview._gap_surface
    assert not preview.playing
    assert old.audio.volume == 0.0
    preview.set_volume(65)
    assert old.audio.volume == 0.0
    preview.set_volume(40)
    preview.set_gap_preview(False)
    assert old.audio.volume == 0.4
    assert preview._stack.currentWidget() is preview._video
    preview.start_playback()
    assert preview.playing
    second = SimpleNamespace(path=tmp_path / "second.mka", video_track=None)
    preview.load(second)
    assert old.url.isEmpty()
    assert old.audio is None and old.video is None
    assert preview._player.video is None
    assert preview._player.audio.volume == 0.4
    preview.set_gap_preview(False)
    assert preview._stack.currentWidget() is preview._gap_surface
    assert preview._player.audio.volume == 0.4  # black picture is not an audio gap

    # Simulate queued callbacks from the stopped/replaced backend.
    old.positionChanged.emit(1000)
    old.errorOccurred.emit(old.Error.ResourceError, "old error")
    assert positions == [6000]
    assert not preview.has_error
    preview._player.errorOccurred.emit(old.Error.ResourceError, "new error")
    assert preview.has_error and not preview.can_play
    assert "new error" in preview.status
    preview.release()
    assert preview._player is None
    assert not preview.can_play


def test_independent_audio_routing_muting_and_retirement(qtbot, tmp_path, monkeypatch):
    from xenon.features.editing.domain.models import EditSource, EditTrack, SourceIdentity

    monkeypatch.setattr(module, "QMediaPlayer", FakePlayer)
    monkeypatch.setattr(module, "QAudioOutput", FakeAudio)
    monkeypatch.setattr(module, "QVideoWidget", QWidget)
    preview = module.MediaPreview()
    qtbot.addWidget(preview)
    source = EditSource(SourceIdentity(tmp_path / "source.mkv", 1, 2, 3, 4, 5), 6000, None,
                        EditTrack(0, "video", "h264"),
                        (EditTrack(1, "audio", "aac"), EditTrack(2, "audio", "aac")), ())
    preview.load(source)
    video_player = preview._player
    preview.set_audio_track(1)
    preview.set_volume(60)
    audio = preview.begin_independent(audio_required=True)
    audio_player = audio._player
    assert video_player.audio.volume == 0
    assert audio_player.video is None
    assert audio_player.audio.volume == 0
    assert preview.active_audio_track == 1
    assert not audio_player.url.isEmpty()
    preview.set_gap_preview(False)
    preview.start_playback()
    assert video_player.audio.volume == 0
    audio.set_gap_preview(False)
    audio.start_playback()
    assert audio_player.audio.volume == 0.6
    preview.set_volume(20)
    assert video_player.audio.volume == 0
    assert audio_player.audio.volume == 0.2
    preview.set_gap_preview(True)
    assert not preview.playing and audio.playing
    assert preview._stack.currentWidget() is preview._gap_surface
    audio.set_gap_preview(True)
    assert not audio.playing and audio_player.audio.volume == 0
    preview.set_audio_track(0)
    assert audio_player.track == 0
    preview.end_independent()
    assert audio_player.url.isEmpty() and audio_player.audio is None
    assert video_player.track == 0
    preview.set_gap_preview(False)
    assert video_player.audio.volume == 0.2
    audio_player.errorOccurred.emit(audio_player.Error.ResourceError, "old error")
    assert not preview.has_error
    preview.release()
    assert video_player.url.isEmpty()
