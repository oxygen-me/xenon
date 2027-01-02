"""Conservative, deterministic hardware-based scheduling presets."""

from dataclasses import dataclass

from xenon.shared.tasks.preferences import SchedulingPreferences

GIB = 1024 ** 3


@dataclass(frozen=True)
class HardwareCapacity:
    """Local CPU availability and usable physical memory; None means unknown."""

    logical_processors: int | None
    physical_memory_bytes: int | None

    @property
    def complete(self) -> bool:
        return (_positive(self.logical_processors)
                and _positive(self.physical_memory_bytes))


def _positive(value: int | None) -> bool:
    return type(value) is int and value > 0


def recommend_scheduling(hardware: HardwareCapacity) -> SchedulingPreferences:
    """Return a starting preset, not a benchmark or automatic admission policy.

    Require both adequate CPU and memory to raise limits. FFmpeg processes
    already use multiple threads, so even high-end systems get only three
    concurrent processing jobs. Thresholds allow for hardware-reserved RAM.
    """
    cpu = hardware.logical_processors
    ram = hardware.physical_memory_bytes
    if ((_positive(cpu) and cpu < 2)
            or (_positive(ram) and ram < 4 * GIB)):
        return SchedulingPreferences(max_concurrent_downloads=1)
    if not hardware.complete:
        return SchedulingPreferences()
    if cpu >= 16 and ram >= 28 * GIB:
        downloads, processing = 6, 3
    elif cpu >= 8 and ram >= 14 * GIB:
        downloads, processing = 4, 2
    elif cpu >= 4 and ram >= 7 * GIB:
        downloads, processing = 3, 1
    else:
        return SchedulingPreferences()
    return SchedulingPreferences(
        max_concurrent_downloads=downloads,
        max_concurrent_conversions=processing,
        max_concurrent_editor_exports=min(processing, 2),
        max_concurrent_image_exports=min(processing, 2),
        max_concurrent_processing=processing,
    )
