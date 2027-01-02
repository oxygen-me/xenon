"""Remote CLI operations through real task services with synthetic media metadata."""

from dataclasses import replace
from unittest.mock import Mock

from tests.cli.test_cli_runtime import configure
from xenon.application.startup.profile import PROFILE_LOCK_NAME
from xenon.cli import media_download
from xenon.cli.contracts import MediaDownloadCommand
from xenon.features.downloads.domain.models import DownloadResult
from xenon.features.downloads.domain.remote_media import RemoteFormat, RemoteMediaInfo
from xenon.shared.errors import OperationCancelledError, OperationError, ValidationError

URL = "https://example.invalid/first?token=private-test-value"
OTHER = "https://example.invalid/second"
FORMATS = (
    RemoteFormat("combined", "mp4", video_codec="avc1", audio_codec="mp4a.40.2", height=720),
    RemoteFormat("video", "mp4", video_codec="avc1", audio_codec="none", height=1080),
    RemoteFormat("audio", "m4a", video_codec="none", audio_codec="mp4a.40.2"),
    RemoteFormat("protected", "mp4", video_codec="avc1", audio_codec="mp4a.40.2", height=2160, has_drm=True),
)


def info(url, **kwargs):
    return RemoteMediaInfo(url, "fixture", "First" if url == URL else "Second", duration=2, formats=FORMATS)


def fake_tools(monkeypatch, root):
    extractor, downloader = Mock(), Mock()
    extractor.extract.side_effect = info

    def execute(request, **kwargs):
        assert (root / PROFILE_LOCK_NAME).exists()
        request.output_path.write_bytes(b"fixture")
        return DownloadResult(request.url, request.output_path, 7, 0.1)

    downloader.download.side_effect = execute
    monkeypatch.setattr(media_download, "YtDlpEngine", Mock(return_value=extractor))
    monkeypatch.setattr(media_download, "DownloadEngine", Mock(return_value=downloader))
    return extractor, downloader


def reject(command, expected):
    try:
        media_download.download_media(command)
    except ValidationError as error:
        assert expected.lower() in str(error).lower(), str(error)
    else:
        raise AssertionError("Expected validation failure")


def test_inspection_only_and_known_protected_format(qt_app, tmp_path, monkeypatch):
    root, _, _, _ = configure(qt_app, tmp_path, monkeypatch)
    extractor, downloader = fake_tools(monkeypatch, root)
    extractor.extract.side_effect = lambda url, **kwargs: replace(info(url), title="Example private-test-value")
    report = media_download.inspect_url(URL)
    assert report.title == "Example [redacted]"
    assert len(report.formats) == 4
    assert report.formats[0].selectable
    assert report.formats[-1].has_drm and not report.formats[-1].selectable
    assert not (root / PROFILE_LOCK_NAME).exists()
    downloader.download.assert_not_called()


def test_media_batch_bom_and_selected_streams(qt_app, tmp_path, monkeypatch):
    root, _, _, _ = configure(qt_app, tmp_path, monkeypatch)
    extractor, downloader = fake_tools(monkeypatch, root)
    paths = tmp_path / "urls.txt"
    paths.write_text(URL + "\n\n" + OTHER, encoding="utf-8-sig")
    result = media_download.download_media(MediaDownloadCommand(
        urls_file=str(paths), output_directory=str(tmp_path), extension="mp4",
    ))
    assert not result.failed
    assert [item.index for item in result.results] == [1, 2]
    assert (tmp_path / "First.mp4").read_bytes() == b"fixture"
    assert (tmp_path / "Second.mp4").read_bytes() == b"fixture"
    assert downloader.download.call_count == 2
    for call in downloader.download.call_args_list:
        assert "protected" not in call.args[0].format_ids
        assert not call.args[0].overwrite
    assert not (root / PROFILE_LOCK_NAME).exists()


def test_format_ids_and_overwrite_review(qt_app, tmp_path, monkeypatch):
    root, _, _, _ = configure(qt_app, tmp_path, monkeypatch)
    extractor, downloader = fake_tools(monkeypatch, root)
    output = tmp_path / "out.mp4"
    output.write_bytes(b"original")
    command = MediaDownloadCommand((URL,), output=str(output), format_ids=("video", "audio"), overwrite=True, yes=True)
    result = media_download.download_media(command)
    assert not result.failed
    call = downloader.download.call_args
    assert call.args[0].overwrite
    assert call.args[0].format_ids == ("video", "audio")
    assert call.kwargs["reviewed_destination"].requested == output.resolve()
    assert output.read_bytes() == b"fixture"


def test_decline_releases_profile_and_never_downloads(qt_app, tmp_path, monkeypatch):
    root, _, _, _ = configure(qt_app, tmp_path, monkeypatch)
    extractor, downloader = fake_tools(monkeypatch, root)
    output = tmp_path / "out.mp4"
    output.write_bytes(b"original")

    def decline(*args, **kwargs):
        assert not (root / PROFILE_LOCK_NAME).exists()
        raise OperationCancelledError("Declined")

    monkeypatch.setattr(media_download, "confirm_replacements", decline)
    try:
        media_download.download_media(MediaDownloadCommand((URL,), output=str(output), overwrite=True))
    except OperationCancelledError:
        pass
    else:
        raise AssertionError("Expected cancellation")
    assert output.read_bytes() == b"original"
    downloader.download.assert_not_called()


def test_review_rejects_changed_output_and_protected_format(qt_app, tmp_path, monkeypatch):
    root, _, _, _ = configure(qt_app, tmp_path, monkeypatch)
    extractor, downloader = fake_tools(monkeypatch, root)
    output = tmp_path / "out.mp4"
    output.write_bytes(b"first")
    command = MediaDownloadCommand((URL,), output=str(output), overwrite=True, yes=True)

    def change(url, **kwargs):
        output.write_bytes(b"unexpected replacement")
        return info(url)

    extractor.extract.side_effect = change
    reject(command, "changed")
    assert output.read_bytes() == b"unexpected replacement"
    extractor.extract.side_effect = info
    reject(replace(command, format_ids=("protected",)), "format")
    downloader.download.assert_not_called()


def test_rejects_invalid_request_before_network(qt_app, tmp_path, monkeypatch):
    root, _, _, _ = configure(qt_app, tmp_path, monkeypatch)
    extractor, downloader = fake_tools(monkeypatch, root)
    command = MediaDownloadCommand((URL,), output=str(tmp_path / "out.mp4"))
    reject(replace(command, urls=("http://example.invalid/first",)), "--allow-http")
    reject(replace(command, urls=(URL, OTHER), format_ids=("combined",)), "one")
    reject(replace(command, yes=True), "--overwrite")
    extractor.extract.assert_not_called()
    downloader.download.assert_not_called()
    assert not root.exists()


def test_extractor_error_redacts_url_and_token(qt_app, tmp_path, monkeypatch):
    root, _, _, _ = configure(qt_app, tmp_path, monkeypatch)
    extractor, downloader = fake_tools(monkeypatch, root)
    extractor.extract.side_effect = OperationError("Failed " + URL + " private-test-value")
    try:
        media_download.inspect_url(URL)
    except OperationError as error:
        assert URL not in str(error)
        assert "private-test-value" not in str(error)
    else:
        raise AssertionError("Expected inspection failure")
    downloader.download.assert_not_called()


def test_actual_execution_selection_rejects_known_protected_format(qt_app, tmp_path, monkeypatch):
    from xenon.features.downloads.domain.models import DownloadRequest
    from xenon.features.downloads.domain.selection import resolve_download_plan
    request = DownloadRequest(URL, tmp_path / "out.mp4", format_ids=("protected",))
    try:
        resolve_download_plan(request, info(URL))
    except ValidationError:
        pass
    else:
        raise AssertionError("Protected stream accepted during execution review")
