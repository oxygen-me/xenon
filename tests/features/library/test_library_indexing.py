from threading import Event
from unittest.mock import Mock

import pytest

from xenon.shared.errors import (
    FileOperationError, MediaProbeError, OperationCancelledError, ValidationError,
)
from xenon.features.library.domain.models import LibraryMediaType
from xenon.features.library.persistence.store import LibraryStore
from xenon.shared.media.models import MediaFormat, MediaInfo
from xenon.shared.tasks.context import TaskContext
from xenon.features.library.application.service import LibraryService


@pytest.fixture
def indexing(tmp_path):
    store = LibraryStore(tmp_path / 'library.sqlite3')
    probe = Mock()
    probe.probe.return_value = MediaInfo(MediaFormat('example', duration=1.0), ())
    manager = Mock()
    service = LibraryService(store, probe, manager)
    context = TaskContext(Event(), Mock())
    return service, store, probe, manager, context


def test_recursive_import(tmp_path, indexing):
    service, store, probe, _, context = indexing
    folder = tmp_path / 'media'
    folder.mkdir()
    nested = folder / 'nested'
    nested.mkdir()
    media = nested / 'example.MP4'
    media.write_bytes(b'media')
    (folder / 'notes.txt').write_text('notes')
    result = service._import(context, (folder, media))
    assert result.indexed == 1
    assert not result.failures
    assert store.get(media).size == 5
    assert probe.probe.call_count == 1


def test_explicit_unknown_extension(tmp_path, indexing):
    service, store, probe, _, context = indexing
    path = tmp_path / 'media.custom'
    path.write_bytes(b'media')
    assert service._import(context, (path,)).indexed == 1
    assert store.get(path) is not None
    probe.probe.assert_called_once()


def test_explicit_unknown_probe_failure_keeps_basic_record(tmp_path, indexing):
    service, store, probe, _, context = indexing
    path = tmp_path / 'unrecognized.custom'
    path.write_bytes(b'not media')
    probe.probe.side_effect = MediaProbeError('unsupported')
    result = service._import(context, (path,))
    assert result.indexed == 1 and not result.failures
    entry = store.get(path)
    assert entry.category is LibraryMediaType.UNKNOWN
    assert not entry.has_media_metadata


def test_mixed_folder_import_is_opt_in(tmp_path, indexing):
    service, store, probe, _, context = indexing
    folder = tmp_path / 'mixed'
    folder.mkdir()
    video = folder / 'movie.mkv'
    image = folder / 'cover.png'
    code = folder / 'sample.py'
    binary = folder / 'library.dll'
    unknown = folder / 'data.custom'
    for path in (video, image, code, binary, unknown):
        path.write_bytes(b'example')
    result = service._import(context, (folder,))
    assert result.indexed == 2 and not result.failures
    assert {entry.path for entry in store.load()} == {video, image}
    assert {call.args[0] for call in probe.probe.call_args_list} == {video, image}
    probe.reset_mock()
    result = service._import(context, (folder,), include_non_media=True)
    assert result.indexed == 3 and result.skipped == 2 and not result.failures
    assert store.get(code).category is LibraryMediaType.CODE
    assert store.get(binary).category is LibraryMediaType.BINARY
    assert store.get(unknown).category is LibraryMediaType.UNKNOWN
    assert not store.get(binary).has_media_metadata
    probe.probe.assert_not_called()


def test_explicit_non_media_and_refresh_without_probe(tmp_path, indexing):
    service, store, probe, _, context = indexing
    path = tmp_path / 'notes.txt'
    path.write_bytes(b'notes')
    probe.probe.side_effect = MediaProbeError('unavailable')
    assert service._import(context, (path,)).indexed == 1
    assert store.get(path).category is LibraryMediaType.DOCUMENT
    path.write_bytes(b'new notes')
    assert service._refresh(context).indexed == 1
    assert store.get(path).size == 9
    assert not store.get(path).has_media_metadata
    path.unlink()
    assert service._refresh(context).missing == 1
    assert store.get(path).missing
    probe.probe.assert_not_called()


def test_ambiguous_extension_can_be_explicitly_indexed(tmp_path, indexing):
    service, store, probe, _, context = indexing
    path = tmp_path / 'source.ts'
    path.write_text('export const value = 1;')
    probe.probe.side_effect = MediaProbeError('not a transport stream')
    assert service._import(context, (path,)).indexed == 1
    assert store.get(path).category is LibraryMediaType.UNKNOWN
    assert not store.get(path).has_media_metadata


def test_unchanged_and_modified(tmp_path, indexing):
    service, store, probe, _, context = indexing
    path = tmp_path / 'example.mp4'
    path.write_bytes(b'a')
    service._import(context, (path,))
    assert service._import(context, (path,)).skipped == 1
    path.write_bytes(b'changed')
    assert service._refresh(context).indexed == 1
    assert store.get(path).size == 7
    assert probe.probe.call_count == 2


def test_missing_and_returned(tmp_path, indexing):
    service, store, _, _, context = indexing
    path = tmp_path / 'example.mp4'
    path.write_bytes(b'a')
    service._import(context, (path,))
    path.unlink()
    assert service._refresh(context).missing == 1
    assert store.get(path).missing
    path.write_bytes(b'new')
    assert service._refresh(context).indexed == 1
    assert not store.get(path).missing


def test_failed_reindex_preserves_record(tmp_path, indexing):
    service, store, probe, _, context = indexing
    path = tmp_path / 'example.mp4'
    path.write_bytes(b'a')
    service._import(context, (path,))
    old = store.get(path)
    path.write_bytes(b'changed')
    probe.probe.side_effect = MediaProbeError('failed')
    assert len(service._refresh(context).failures) == 1
    assert store.get(path) == old


def test_cancel_before_import(tmp_path, indexing):
    service, store, probe, _, _ = indexing
    event = Event()
    event.set()
    with pytest.raises(OperationCancelledError):
        service._import(TaskContext(event, Mock()), (tmp_path,))
    assert store.load() == ()
    probe.probe.assert_not_called()


def test_submit(tmp_path, indexing):
    service, _, _, manager, _ = indexing
    assert service.submit_import((tmp_path,)) is manager.submit.return_value
    manager.submit.assert_called_once_with(
        'Import files', service._import, (tmp_path,), include_non_media=False
    )
    manager.reset_mock()
    service.submit_import((tmp_path,), include_non_media=True)
    manager.submit.assert_called_once_with(
        'Import files', service._import, (tmp_path,), include_non_media=True
    )
    with pytest.raises(ValidationError):
        service.submit_import((tmp_path,), include_non_media=1)


def test_changed_during_probe(tmp_path, indexing):
    service, store, probe, _, context = indexing
    path = tmp_path / 'example.mp4'
    path.write_bytes(b'a')
    def change(*args, **kwargs):
        path.write_bytes(b'changed')
        return MediaInfo(MediaFormat('example'), ())
    probe.probe.side_effect = change
    assert len(service._import(context, (path,)).failures) == 1
    assert store.get(path) is None


def test_cancel_during_second_probe(tmp_path, indexing):
    service, store, probe, _, _ = indexing
    first = tmp_path / 'first.mp4'
    second = tmp_path / 'second.mp4'
    first.touch()
    second.touch()
    event = Event()
    context = TaskContext(event, Mock())
    info = probe.probe.return_value

    def inspect(path, **kwargs):
        if path == second:
            event.set()
        return info

    probe.probe.side_effect = inspect
    with pytest.raises(OperationCancelledError):
        service._import(context, (first, second))
    assert store.get(first) is not None
    assert store.get(second) is None
    assert service._lock.acquire(blocking=False)
    service._lock.release()


def test_storage_failure_aborts_indexing(tmp_path, indexing, monkeypatch):
    service, store, probe, _, context = indexing
    first = tmp_path / 'first.mp4'
    second = tmp_path / 'second.mp4'
    first.touch()
    second.touch()
    monkeypatch.setattr(store, 'save', Mock(side_effect=FileOperationError('storage failed')))
    with pytest.raises(FileOperationError, match='storage failed'):
        service._import(context, (first, second))
    assert probe.probe.call_count == 1
    assert service._lock.acquire(blocking=False)
    service._lock.release()


def test_direct_staging_is_not_imported_even_with_non_media(tmp_path, indexing):
    service, store, _, _, context = indexing
    folder = tmp_path / "downloads"
    folder.mkdir()
    stage = folder / ".xenon-direct-abcdefgh"
    stage.mkdir()
    pending = stage / "payload.part"
    pending.write_bytes(b"incomplete")
    complete = folder / "downloaded.txt"
    complete.write_text("completed")
    result = service._import(context, (folder,), include_non_media=True)
    assert result.indexed == 1 and not result.failures
    assert store.get(complete) is not None
    assert store.get(pending) is None

    explicit = service._import(context, (pending,))
    assert explicit.indexed == 0
    assert explicit.failures
    assert store.get(pending) is None
