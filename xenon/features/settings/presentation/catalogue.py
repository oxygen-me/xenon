"""Search metadata for the settings controls actually exposed by the UI."""

from dataclasses import dataclass
from enum import StrEnum
import re

from xenon.shared.dependencies import DEPENDENCIES


class SettingsCategory(StrEnum):
    APPEARANCE = "appearance"
    TASKS = "tasks"
    DIRECTORIES = "directories"
    DEPENDENCIES = "dependencies"
    UPDATES = "updates"


CATEGORY_LABELS = {
    SettingsCategory.APPEARANCE: "Appearance",
    SettingsCategory.TASKS: "Tasks",
    SettingsCategory.DIRECTORIES: "Directories",
    SettingsCategory.DEPENDENCIES: "Dependencies",
    SettingsCategory.UPDATES: "Updates",
}


CATEGORY_KEYWORDS = {
    SettingsCategory.APPEARANCE: "theme display interface",
    SettingsCategory.TASKS: "task scheduling concurrency limits performance recommended hardware ram memory",
    SettingsCategory.DIRECTORIES: "default destinations output folders save location paths",
    SettingsCategory.DEPENDENCIES: "dependency media tools",
    SettingsCategory.UPDATES: "application update upgrade",
}


@dataclass(frozen=True)
class SettingEntry:
    key: str
    category: SettingsCategory
    title: str
    description: str
    keywords: str = ""

    def matches(self, query: str) -> bool:
        terms = _words(query)
        haystack = " ".join(_words(" ".join((
            self.key, self.category.value, CATEGORY_LABELS[self.category], CATEGORY_KEYWORDS[self.category],
            self.title, self.description, self.keywords,
        ))))
        return all(term in haystack for term in terms)


def _words(text: str) -> list[str]:
    return re.findall(r"[^\W_]+", text.casefold())


SCHEDULING_ENTRIES = (
    SettingEntry(
        "max_concurrent_processing", SettingsCategory.TASKS, "Total processing jobs",
        "Shared limit for conversions, media downloads and editor/image exports.",
        "scheduler concurrency parallel cpu ffmpeg performance queue batch",
    ),
    SettingEntry(
        "max_concurrent_downloads", SettingsCategory.TASKS, "Downloads",
        "Maximum simultaneous direct and media downloads.",
        "network urls links concurrent parallel batch queue speed",
    ),
    SettingEntry(
        "max_concurrent_conversions", SettingsCategory.TASKS, "Conversions",
        "Maximum simultaneous file conversions; also limited by total processing.",
        "convert ffmpeg concurrent parallel batch queue",
    ),
    SettingEntry(
        "max_concurrent_editor_exports", SettingsCategory.TASKS, "Editor exports",
        "Maximum simultaneous video and audio editor exports.",
        "edit render concurrent parallel processing",
    ),
    SettingEntry(
        "max_concurrent_image_exports", SettingsCategory.TASKS, "Image exports",
        "Maximum simultaneous image and GIF exports.",
        "images photo gif render concurrent parallel processing",
    ),
)

ENTRIES = {entry.key: entry for entry in (
    SettingEntry("theme", SettingsCategory.APPEARANCE, "Theme",
                 "Light or dark interface; applies immediately.", "color colour display mode ui visual"),
    SettingEntry("accent", SettingsCategory.APPEARANCE, "Accent color",
                 "Custom highlight, selection and focus color; applies immediately.",
                 "colour picker hex rgb tint highlight selection focus palette default reset ui visual"),
    *SCHEDULING_ENTRIES,
    SettingEntry("download_directory", SettingsCategory.DIRECTORIES, "Download folder",
                 "Initial destination for direct and media downloads, batches and torrents.",
                 "download directory default location save folder transfers"),
    SettingEntry("export_directory", SettingsCategory.DIRECTORIES, "Export folder",
                 "Initial destination for single and batch conversions and editor exports.",
                 "convert edit directory default location output folder render save"),
    *(SettingEntry(
        spec.search_key, SettingsCategory.DEPENDENCIES, spec.title, spec.purpose,
        " ".join((spec.provider, *spec.features, spec.key.replace("-", ""),
                  "check install repair remove restore rollback recovery managed dependencies version status source notices catalogue")),
    ) for spec in DEPENDENCIES.values()),
    SettingEntry("ffmpeg_path", SettingsCategory.DEPENDENCIES, "FFmpeg / FFprobe directory",
                 "Custom tool path or automatic discovery; requires restart.",
                 "folder executable location directory dependency path paths custom tool override"),
    SettingEntry("ytdlp_path", SettingsCategory.DEPENDENCIES, "yt-dlp executable",
                 "Custom tool path or automatic discovery; requires restart.",
                 "ytdlp yt dlp folder executable location directory dependency path paths custom tool override"),
    SettingEntry("application_updates", SettingsCategory.UPDATES, "Application updates",
                 "Installed version, check for updates, download and install.",
                 "upgrade release page changelog version github maintenance"),
)}
