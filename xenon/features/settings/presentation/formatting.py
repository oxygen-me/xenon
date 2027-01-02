"""Readable descriptions of saved settings and advisory presets."""

from xenon.features.settings.domain.models import ApplicationSettings
from xenon.shared.tasks.preferences import SchedulingPreferences
from xenon.shared.tasks.recommendations import GIB, HardwareCapacity


def path_summary(settings: ApplicationSettings) -> str:
    if settings.ffmpeg_directory is None and settings.ytdlp_path is None:
        return "Automatic discovery for both tools."
    ffmpeg = "Custom path" if settings.ffmpeg_directory else "Automatic"
    ytdlp = "Custom path" if settings.ytdlp_path else "Automatic"
    return f"FFmpeg: {ffmpeg} · yt-dlp: {ytdlp}"


def draft_has_changes(ffmpeg: str, ytdlp: str, saved: ApplicationSettings) -> bool:
    return (ffmpeg, ytdlp) != (
        str(saved.ffmpeg_directory or ""), str(saved.ytdlp_path or ""),
    )


def active_saved_description(active: ApplicationSettings, saved: ApplicationSettings) -> str:
    if (active.ffmpeg_directory, active.ytdlp_path) == (saved.ffmpeg_directory, saved.ytdlp_path):
        return ""
    return "\n".join((
        "Running configuration:",
        f"FFmpeg: {active.ffmpeg_directory or 'Automatic discovery'}",
        f"yt-dlp: {active.ytdlp_path or 'Automatic discovery'}",
        "Saved for next restart:",
        f"FFmpeg: {saved.ffmpeg_directory or 'Automatic discovery'}",
        f"yt-dlp: {saved.ytdlp_path or 'Automatic discovery'}",
    ))


def restart_needed(*, startup_error: str | None, restart_required: bool,
                   installed: bool, pending_replacement: bool) -> bool:
    return installed or pending_replacement or (restart_required and not startup_error)


def restart_notice(*, startup_error: str | None, restart_required: bool,
                   installed: bool, pending_replacement: bool) -> str:
    messages = []
    if startup_error:
        messages.append(
            f"Configuration error: {startup_error}. Defaults are active; the existing file is protected."
        )
    if restart_needed(
            startup_error=startup_error, restart_required=restart_required,
            installed=installed, pending_replacement=pending_replacement):
        messages.append("Restart required.")
    return "\n".join(messages)


def hardware_summary(hardware: HardwareCapacity) -> str:
    cpu, ram = hardware.logical_processors, hardware.physical_memory_bytes
    processor = "1 logical processor" if cpu == 1 else f"{cpu} logical processors"
    return " · ".join((
        processor if cpu else "CPU count unavailable",
        f"{ram / GIB:.1f} GiB RAM" if ram else "RAM unavailable",
    ))


def scheduling_summary(preferences: SchedulingPreferences) -> str:
    downloads = preferences.max_concurrent_downloads
    processing = preferences.max_concurrent_processing
    return (f"{downloads} download{'s' if downloads != 1 else ''}, "
            f"{processing} processing job{'s' if processing != 1 else ''}")
