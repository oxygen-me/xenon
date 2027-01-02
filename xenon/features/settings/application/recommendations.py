"""Read a local, advisory task preset shared by onboarding and Settings."""

from dataclasses import dataclass

from xenon.infrastructure.tasks.hardware import detect_task_hardware
from xenon.shared.tasks.preferences import SchedulingPreferences
from xenon.shared.tasks.recommendations import HardwareCapacity, recommend_scheduling


@dataclass(frozen=True)
class SchedulingRecommendation:
    hardware: HardwareCapacity
    preferences: SchedulingPreferences


def read_scheduling_recommendation() -> SchedulingRecommendation:
    hardware = detect_task_hardware()
    return SchedulingRecommendation(hardware, recommend_scheduling(hardware))
