"""Verified installation, deferred lifecycle operations and startup recovery."""
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
import zipfile
from pathlib import Path
from threading import Lock
from time import sleep
from uuid import uuid4

from xenon.shared.errors import OperationError, XenonError
from xenon.shared.dependencies import (
    ArchivedDependency, DEPENDENCIES, ManagedDependencyState, ManagedRecordState, dependency_spec,
)

from xenon.infrastructure.dependencies.ffmpeg.locator import FFmpegInstallation, FFmpegLocator
from xenon.infrastructure.network.https import open_https
from xenon.infrastructure.processes.capture import run_managed
from xenon.infrastructure.dependencies.ytdlp.locator import YtDlpLocator

FFMPEG = DEPENDENCIES["ffmpeg"].release_endpoint
YTDLP = DEPENDENCIES["yt-dlp"].release_endpoint
LIMIT = 512 * 1024 * 1024


def download(context, url, destination, limit):
    import time

    digest = hashlib.sha256()
    total = 0
    payload = destination.name == 'payload'

    if payload:
        context.report_detail('Connecting to download server...')

    with open_https(url, timeout=15) as response:
        if not response.geturl().startswith('https://'):
            raise OperationError('Insecure download redirect.')

        headers = getattr(response, 'headers', None) or {}
        raw = headers.get('Content-Length')
        length = (
            int(raw) if isinstance(raw, str) and re.fullmatch(r'[0-9]{1,12}', raw)
            else None
        )
        if length is not None and length > limit:
            raise OperationError('Download exceeds size limit.')

        started = time.monotonic()
        last_report = None
        if payload:
            context.report_detail('Connected. Waiting for download data...')

        with destination.open('xb') as output:
            while True:
                context.raise_if_cancelled()
                try:
                    chunk = response.read(65536)
                except TimeoutError as exc:
                    context.raise_if_cancelled()
                    raise OperationError(
                        f'Download timed out after receiving {total:,} bytes.'
                    ) from exc

                if not chunk:
                    break

                total += len(chunk)
                if total > limit:
                    raise OperationError('Download exceeds size limit.')

                digest.update(chunk)
                output.write(chunk)

                now = time.monotonic()
                if payload and (last_report is None or now - last_report >= 0.5):
                    speed = total / max(now - started, 0.001)
                    detail = (
                        f'Downloading: {total / 1048576:.2f} MiB'
                        f' — {speed / 1048576:.2f} MiB/s'
                    )
                    if length:
                        fraction = min(1.0, total / length)
                        seconds = int(max(0, length - total) / speed)
                        minutes, seconds = divmod(seconds, 60)
                        detail += (
                            f' — {length / 1048576:.2f} MiB total'
                            f' ({fraction:.0%}) — ETA {minutes}:{seconds:02d}'
                        )
                        context.report_progress(75 * fraction)
                    else:
                        detail += ' — total size unknown'
                    context.report_detail(detail)
                    last_report = now

    context.raise_if_cancelled()
    if length is not None and total != length:
        raise OperationError('Incomplete download.')
    if payload:
        context.report_progress(75)

    return digest.hexdigest()


def checksum(text, name=None):
    matches = []
    for line in text.splitlines():
        fields = line.split()
        if fields and re.fullmatch(r'[a-fA-F0-9]{64}', fields[0]):
            if name is None or (len(fields) == 2 and fields[1].lstrip('*') == name):
                matches.append(fields[0].lower())
    if len(matches) != 1:
        raise OperationError('Missing or ambiguous checksum.')
    return matches[0]


def extract_pair(context, archive, destination):
    destination.mkdir()
    with zipfile.ZipFile(archive) as source:
        for name in ('ffmpeg.exe', 'ffprobe.exe'):
            matches = [i for i in source.infolist() if i.filename.split('/')[-2:] == ['bin', name]]
            if len(matches) != 1:
                raise OperationError('Missing or duplicate executable in archive.')
            member = matches[0]
            mode = stat.S_IFMT(member.external_attr >> 16)
            if mode not in (0, stat.S_IFREG) or not 0 < member.file_size <= LIMIT:
                raise OperationError('Invalid archive executable.')
            with source.open(member) as stream, (destination / name).open('xb') as output:
                while True:
                    context.raise_if_cancelled()
                    chunk = stream.read(65536)
                    if not chunk:
                        break
                    output.write(chunk)


TOOLS = tuple(DEPENDENCIES)
MANIFEST = '.xenon-installation.json'
_LOCK = Lock()


def _present(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def _check_path(path, *, directory):
    """Never follow managed symlinks or Windows reparse points."""
    info = path.lstat()
    if (stat.S_ISLNK(info.st_mode)
            or getattr(info, 'st_file_attributes', 0)
            & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400)
            or not (stat.S_ISDIR(info.st_mode) if directory
                    else stat.S_ISREG(info.st_mode))):
        raise OperationError(f'Unsafe managed path: {path}')
    return info


def _paths(root, tool):
    tool = dependency_spec(tool).key
    return root / tool, root / ('.pending-' + tool), root / ('.backup-' + tool)


def _executables(tool):
    return dependency_spec(tool).executables


def _validate(directory, tool):
    _check_path(directory, directory=True)
    if tool == 'ffmpeg':
        _check_path(directory / 'bin', directory=True)
    for name in _executables(tool):
        _check_path(directory / name, directory=False)
    if tool == 'ffmpeg':
        result = FFmpegLocator._validate_directory(directory / 'bin', 'managed')
    else:
        result = YtDlpLocator._validate_executable(directory / 'yt-dlp.exe', 'managed')
    if result is None:
        raise OperationError(f'Staged {tool} installation failed validation.')
    return result


def _version(tool, installation):
    if tool == 'yt-dlp':
        version = getattr(installation, 'version', None)
        return version if isinstance(version, str) else None
    if not isinstance(installation, FFmpegInstallation):
        return None
    if installation.version:
        return installation.version
    try:
        result = run_managed([str(installation.ffmpeg_path), '-version'], timeout=5)
        match = re.match(r'ffmpeg version (\S+)', result.stdout)
        if result.returncode == 0 and match:
            return match.group(1)
    except (XenonError, OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
        pass
    return None


def _digest(path, context=None):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        while chunk := stream.read(65536):
            if context is not None:
                context.raise_if_cancelled()
            digest.update(chunk)
    return digest.hexdigest()


def _record(directory, tool, version, context):
    info = {
        'tool': tool,
        'version': version,
        'sha256': {name: _digest(directory / name, context) for name in _executables(tool)},
    }
    with (directory / MANIFEST).open('x', encoding='utf-8') as stream:
        json.dump(info, stream)
        stream.flush()
        os.fsync(stream.fileno())


def _read_record(directory, tool):
    _check_path(directory, directory=True)
    path = directory / MANIFEST
    _check_path(path, directory=False)
    with path.open('rb') as stream:
        raw = stream.read(8193)
    try:
        if len(raw) > 8192:
            raise ValueError
        info = json.loads(raw)
        if (not isinstance(info, dict) or info.get('tool') != tool
                or not isinstance(info.get('sha256'), dict)
                or set(info['sha256']) != set(_executables(tool))
                or (info.get('version') is not None
                    and not isinstance(info['version'], str))):
            raise ValueError
        for digest in info['sha256'].values():
            if not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest):
                raise ValueError
    except (ValueError, UnicodeError, RecursionError) as error:
        raise OperationError('Invalid managed installation record.') from error
    return info


def _verify(directory, tool, context=None):
    info = _read_record(directory, tool)
    if tool == 'ffmpeg':
        _check_path(directory / 'bin', directory=True)
    for name, expected in info['sha256'].items():
        path = directory / name
        _check_path(path, directory=False)
        if _digest(path, context) != expected:
            raise OperationError(f'{tool} staged executable checksum mismatch.')
    if context is not None:
        context.raise_if_cancelled()
    return _validate(directory, tool)



def _resolve_ffmpeg_release(context, work):
    """Resolve the latest stable Gyan FFmpeg release."""
    metadata = work / 'release.json'

    download(context, FFMPEG, metadata, 1024 * 1024)

    try:
        release = json.loads(
            metadata.read_text(encoding='utf-8')
        )
    except (ValueError, UnicodeError, RecursionError) as error:
        raise OperationError(
            'Invalid FFmpeg release metadata.'
        ) from error

    if not isinstance(release, dict):
        raise OperationError('Invalid FFmpeg release metadata.')

    if release.get('draft') or release.get('prerelease'):
        raise OperationError('FFmpeg release is not stable.')

    version = release.get('tag_name')

    if not isinstance(version, str) or not re.fullmatch(
        r'\d+\.\d+(?:\.\d+)*', version
    ):
        raise OperationError('Invalid FFmpeg release version.')

    asset_name = f'ffmpeg-{version}-essentials_build.zip'

    assets = release.get('assets')

    if not isinstance(assets, list):
        raise OperationError('Missing FFmpeg release assets.')

    matches = [
        asset for asset in assets
        if isinstance(asset, dict)
        and asset.get('name') == asset_name
    ]

    if len(matches) != 1:
        raise OperationError(
            'Missing or ambiguous FFmpeg release archive.'
        )

    asset = matches[0]

    url = (
        DEPENDENCIES['ffmpeg'].release_url + f'/download/{version}/{asset_name}'
    )

    if asset.get('browser_download_url') != url:
        raise OperationError('Unexpected FFmpeg download URL.')

    digest = asset.get('digest')

    if not isinstance(digest, str) or not re.fullmatch(
        r'sha256:[a-fA-F0-9]{64}', digest
    ):
        raise OperationError('Missing or invalid FFmpeg checksum.')

    size = asset.get('size')

    if type(size) is not int or not 0 < size <= LIMIT:
        raise OperationError('Invalid FFmpeg archive size.')

    return url, digest[7:].lower(), size


def _prepare(context, work, tool):
    payload = work / 'payload'
    expected_size = None
    context.report_detail(f'Checking latest {tool} release...')

    if tool == 'ffmpeg':
        url, expected, expected_size = _resolve_ffmpeg_release(
            context, work
        )
    elif tool == 'yt-dlp':
        manifest = work / 'checksum'
        url = YTDLP + 'yt-dlp.exe'

        download(
            context,
            YTDLP + 'SHA2-256SUMS',
            manifest,
            65536,
        )

        expected = checksum(
            manifest.read_text(encoding='utf-8'),
            'yt-dlp.exe',
        )
    else:
        raise OperationError('Unknown dependency.')

    actual = download(context, url, payload, LIMIT)
    context.report_detail('Verifying download checksum...')

    if expected_size is not None:
        if payload.stat().st_size != expected_size:
            raise OperationError('Download size mismatch.')

    if actual != expected:
        raise OperationError('Download checksum mismatch.')

    context.report_progress(80)
    context.report_detail('Preparing installation...')

    staged = work / 'staged'
    staged.mkdir()

    if tool == 'ffmpeg':
        extract_pair(context, payload, staged / 'bin')
    else:
        shutil.move(payload, staged / 'yt-dlp.exe')

    context.raise_if_cancelled()

    context.report_detail('Validating staged executables...')
    installation = _validate(staged, tool)

    context.raise_if_cancelled()

    version = _version(tool, installation)
    context.report_detail('Recording verified installation...')
    _record(staged, tool, version, context)

    context.raise_if_cancelled()
    context.report_progress(95)

    return staged



def _publish_staged(context, staged, destination):
    """Retry transient Windows locks without replacing an existing target."""
    for attempt in range(40):
        context.raise_if_cancelled()
        if _present(destination):
            raise OperationError('Managed installation already exists.')
        try:
            staged.rename(destination)
            return
        except OSError as error:
            if getattr(error, 'winerror', None) not in (5, 32, 33):
                raise
            if attempt == 39:
                raise OperationError(
                    'Windows denied the final installation move after repeated attempts. '
                    'Close applications using the managed files and check Windows Security '
                    f'protection history before retrying. ({error})'
                ) from error
            if attempt == 0:
                context.report_detail('Waiting for Windows to release the staged files...')
            sleep(0.25)


def _stage(context, root, tool, *, replacement):
    target, pending, _ = _paths(root, tool)
    with _LOCK:
        root.mkdir(parents=True, exist_ok=True)
        _check_path(root, directory=True)
        _require_idle(root, tool)
        if replacement:
            if not _present(target):
                raise OperationError('No managed installation to replace.')
            _check_path(target, directory=True)
            destination = pending
        else:
            if _present(target):
                raise OperationError('Managed installation already exists.')
            destination = target
        with tempfile.TemporaryDirectory(prefix='.install-', dir=root) as temporary:
            staged = _prepare(context, Path(temporary), tool)
            context.raise_if_cancelled()
            context.report_detail('Finalizing managed installation...')
            _publish_staged(context, staged, destination)
    context.report_progress(100)
    return destination


def install(context, root: Path, tool: str):
    return _stage(context, root, tool, replacement=False)


def stage_update(context, root: Path, tool: str):
    """Download and validate a replacement without touching the active tools."""
    return _stage(context, root, tool, replacement=True)


def _removal_marker(root, tool):
    return root / ('.remove-' + dependency_spec(tool).key + '.json')


def _require_idle(root, tool):
    _, pending, backup = _paths(root, tool)
    if any(_present(path) for path in (pending, backup, _removal_marker(root, tool))):
        raise OperationError('Managed dependency recovery, replacement or removal is pending. Restart first.')


def _previous_path(root, tool, archive_id):
    if not isinstance(archive_id, str) or not re.fullmatch(r'[a-f0-9]{32}', archive_id):
        raise OperationError('Invalid managed recovery copy identity.')
    return root / f'.previous-{dependency_spec(tool).key}-{archive_id}'


def _archive(path, kind, tool):
    destination = path.parent / f'.{kind}-{tool}-{uuid4().hex}'
    path.rename(destination)
    return destination


def _directory_identity(directory):
    info = _check_path(directory, directory=True)
    return [info.st_dev, info.st_ino]


def _write_json(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream)
        stream.flush()
        os.fsync(stream.fileno())


def _read_removal(root, tool):
    marker = _removal_marker(root, tool)
    _check_path(marker, directory=False)
    with marker.open('rb') as stream:
        raw = stream.read(4097)
    try:
        if len(raw) > 4096:
            raise ValueError
        value = json.loads(raw)
        if not isinstance(value, dict) or value.get('tool') != tool:
            raise ValueError
        identity = value.get('identity')
        if (not isinstance(identity, list) or len(identity) != 2
                or any(type(part) is not int or part < 0 for part in identity)
                or identity[1] == 0):
            raise ValueError
        archive = _previous_path(root, tool, value.get('archive_id'))
    except (ValueError, UnicodeError, RecursionError, OperationError) as error:
        raise OperationError('Invalid managed removal record.') from error
    return marker, archive, identity


def stage_remove(context, root: Path, tool: str):
    """Record removal intent without moving files accessible to active jobs."""
    target, _, _ = _paths(root, tool)
    with _LOCK:
        _check_path(root, directory=True)
        _require_idle(root, tool)
        if not _present(target):
            raise OperationError('No managed installation to remove.')
        identity = _directory_identity(target)
        if identity[1] == 0:
            raise OperationError('Unable to identify the managed installation safely.')
        archive_id = uuid4().hex
        if _present(_previous_path(root, tool, archive_id)):
            raise OperationError('Managed recovery copy already exists.')
        marker = _removal_marker(root, tool)
        with tempfile.TemporaryDirectory(prefix='.install-', dir=root) as temporary:
            staged = Path(temporary) / 'removal.json'
            context.report_detail('Staging managed removal for next launch...')
            _write_json(staged, {'tool': tool, 'identity': identity, 'archive_id': archive_id})
            _publish_staged(context, staged, marker)
    context.report_progress(100)
    return marker


def _recover_removal(root, tool):
    target, pending, backup = _paths(root, tool)
    marker = _removal_marker(root, tool)
    if _present(pending) or _present(backup):
        raise OperationError('Conflicting managed removal and replacement; left intact.')
    try:
        _, archive, identity = _read_removal(root, tool)
    except OperationError as error:
        _archive(marker, 'rejected-removal', tool)
        return [f'{tool}: rejected managed removal record; files left intact: {error}']
    if _present(archive):
        if _directory_identity(archive) != identity or _present(target):
            _archive(marker, 'rejected-removal', tool)
            return [f'{tool}: conflicting removal recovery copy; managed files left intact.']
        # The directory was already renamed, but the marker had not been cleared.
    elif _present(target):
        if _directory_identity(target) != identity:
            _archive(marker, 'rejected-removal', tool)
            return [f'{tool}: managed installation changed after removal was staged; left intact.']
        target.rename(archive)
    else:
        # Another process already removed it; no further files need to move.
        marker.unlink()
        return [f'{tool}: managed installation already absent; removal cleared.']
    marker.unlink()
    return [f'{tool}: managed installation removed; files retained as a recovery copy.']


def _check_executable_paths(directory, tool):
    if tool == 'ffmpeg':
        _check_path(directory / 'bin', directory=True)
    for name in _executables(tool):
        _check_path(directory / name, directory=False)


def _archive_candidates(root, tool):
    prefix = f'.previous-{tool}-'
    entries = []
    for directory in root.glob(prefix + '*'):
        archive_id = directory.name[len(prefix):]
        if not re.fullmatch(r'[a-f0-9]{32}', archive_id):
            continue
        try:
            info = _read_record(directory, tool)
            _check_executable_paths(directory, tool)
            recorded = _check_path(directory / MANIFEST, directory=False).st_mtime_ns
        except (OperationError, OSError):
            # Legacy, damaged or unsafe retained copies are never executable
            # rollback candidates. Leave them intact.
            continue
        entries.append((recorded, archive_id, ArchivedDependency(archive_id, info.get('version'))))
    entries.sort(reverse=True)
    return tuple(entry[2] for entry in entries)


def _copy_retained_executable(context, source, destination):
    info = _check_path(source, directory=False)
    if not 0 < info.st_size <= LIMIT:
        raise OperationError('Invalid retained executable size.')
    total = 0
    with source.open('rb') as stream, destination.open('xb') as output:
        while chunk := stream.read(65536):
            context.raise_if_cancelled()
            total += len(chunk)
            if total > LIMIT:
                raise OperationError('Retained executable exceeds size limit.')
            output.write(chunk)
    if total != info.st_size:
        raise OperationError('Retained executable changed while copying.')


def stage_rollback(context, root: Path, tool: str, selection: ArchivedDependency):
    """Copy a recorded archive to a verified pending installation.

    Never execute a retained copy directly or mutate the current installation.
    The normal startup replacement/recovery path also supports an absent target.
    """
    target, pending, _ = _paths(root, tool)
    if not isinstance(selection, ArchivedDependency):
        raise OperationError('Invalid managed recovery copy selection.')
    archive = _previous_path(root, tool, selection.archive_id)
    with _LOCK:
        _check_path(root, directory=True)
        _require_idle(root, tool)
        if _present(target):
            _check_path(target, directory=True)
        info = _read_record(archive, tool)
        if info.get('version') != selection.recorded_version:
            raise OperationError('Managed recovery copy changed. Check current tools.')
        _check_executable_paths(archive, tool)
        with tempfile.TemporaryDirectory(prefix='.install-', dir=root) as temporary:
            staged = Path(temporary) / 'staged'
            staged.mkdir()
            context.report_detail('Copying retained managed executables...')
            for name in _executables(tool):
                context.raise_if_cancelled()
                destination = staged / name
                destination.parent.mkdir(parents=True, exist_ok=True)
                _copy_retained_executable(context, archive / name, destination)
            _write_json(staged / MANIFEST, info)
            context.report_progress(60)
            context.report_detail('Verifying retained executable checksums and versions...')
            _verify(staged, tool, context)
            context.report_progress(95)
            _publish_staged(context, staged, pending)
    context.report_progress(100)
    return pending


def _recover_tool(root, tool):
    target, pending, backup = _paths(root, tool)
    if _present(_removal_marker(root, tool)):
        return _recover_removal(root, tool)
    messages = []
    if _present(backup):
        _check_path(backup, directory=True)
        if not _present(target):
            backup.rename(target)
            messages.append(f'{tool}: restored interrupted replacement.')
        else:
            _check_path(target, directory=True)
            if _present(pending):
                raise OperationError('Conflicting managed replacement directories; left intact.')
            try:
                _verify(target, tool)
            except (OperationError, OSError):
                _archive(target, 'rejected', tool)
                backup.rename(target)
                messages.append(f'{tool}: rolled back invalid replacement.')
            else:
                _archive(backup, 'previous', tool)
                messages.append(f'{tool}: completed interrupted replacement.')
    if not _present(pending):
        return messages
    try:
        _verify(pending, tool)
    except (OperationError, OSError) as error:
        # Rename only the pending entry; never delete or follow it.
        _archive(pending, 'rejected', tool)
        messages.append(f'{tool}: rejected staged replacement: {error}')
        return messages

    if _present(target):
        _check_path(target, directory=True)
        target.rename(backup)
    try:
        pending.rename(target)
    except OSError:
        if _present(backup) and not _present(target):
            backup.rename(target)
        raise
    try:
        _verify(target, tool)
    except (OperationError, OSError) as error:
        _archive(target, 'rejected', tool)
        if _present(backup):
            backup.rename(target)
        messages.append(f'{tool}: replacement failed; previous installation restored if available: {error}')
        return messages
    if _present(backup):
        _archive(backup, 'previous', tool)
    messages.append(f'{tool}: managed replacement activated.')
    return messages


def recover_updates(root: Path) -> tuple[str, ...]:
    """Run before any dependency locator or worker is created.

    A caller must exclude other running applications sharing this tools root.
    Incomplete download directories are ignored; old tools are retained.
    """
    messages = []
    with _LOCK:
        try:
            if not _present(root):
                return ()
            _check_path(root, directory=True)
        except (OperationError, OSError) as error:
            return (f'Managed dependency recovery: {error}',)
        for tool in TOOLS:
            try:
                messages.extend(_recover_tool(root, tool))
            except (OperationError, OSError) as error:
                messages.append(f'{tool}: recovery incomplete: {error}')
    return tuple(messages)


def managed_snapshot(root: Path, tool: str) -> ManagedDependencyState:
    """Observe managed files and recorded versions without running or hashing them."""
    target, pending, backup = _paths(root, tool)
    installed = queued = recovery = complete = removal = False
    archives = ()
    record = ManagedRecordState.ABSENT
    version = staged_version = None
    try:
        if _present(root):
            _check_path(root, directory=True)
        installed = _present(target)
        queued = _present(pending)
        recovery = _present(backup)
        removal = _present(_removal_marker(root, tool))
        if removal:
            _read_removal(root, tool)
        if installed:
            _check_path(target, directory=True)
            record = ManagedRecordState.UNRECORDED
            if _present(target / MANIFEST):
                try:
                    version = _read_record(target, tool).get('version')
                    record = ManagedRecordState.RECORDED
                except (OperationError, OSError):
                    record = ManagedRecordState.INVALID
            # Only inspect the known executable paths; missing/damaged files
            # are repairable by staging a replacement, never by deleting them.
            try:
                _check_executable_paths(target, tool)
                complete = True
            except (OperationError, OSError):
                complete = False
        if queued:
            staged_version = _read_record(pending, tool).get('version')
        if recovery:
            _check_path(backup, directory=True)
        if _present(root):
            archives = _archive_candidates(root, tool)
    except (OperationError, OSError) as error:
        problem = str(error)
    else:
        problem = None
    return ManagedDependencyState(
        installed=installed, record=record, recorded_version=version,
        files_complete=complete, replacement_pending=queued,
        staged_version=staged_version, recovery_pending=recovery, error=problem,
        removal_pending=removal, archives=archives,
    )


def managed_status(root: Path, tool: str) -> tuple[bool, bool, str]:
    """Compatibility summary for callers of the original installer contract."""
    state = managed_snapshot(root, tool)
    if state.error:
        return False, True, f'managed state unavailable: {state.error}'
    status = 'not installed'
    if state.installed:
        status = 'installed (version not recorded)'
        if state.record is ManagedRecordState.INVALID:
            status = 'installed (invalid version record; repair available)'
        elif state.recorded_version:
            status = 'installed: ' + state.recorded_version
    if state.replacement_pending:
        status += '; replacement pending' + (': ' + state.staged_version if state.staged_version else '')
    if state.removal_pending:
        status += '; removal pending'
    if state.recovery_pending:
        status += '; recovery pending'
    return state.installed, state.blocked, status
