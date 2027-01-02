"""Application contract for optional one-time setup under the profile lock."""

from dataclasses import replace
from pathlib import Path

from xenon.features.settings.domain.models import DirectoryPreferences, validate_directories
from xenon.features.settings.persistence.onboarding import OnboardingStore, SetupSnapshot
from xenon.infrastructure.dependencies.installer import managed_snapshot
from xenon.shared.appearance import AppearancePreferences
from xenon.shared.dependencies import DEPENDENCIES, ManagedOperation
from xenon.shared.errors import ValidationError
from xenon.features.settings.application.recommendations import read_scheduling_recommendation


class OnboardingSession:
    def __init__(self, root: Path, store: OnboardingStore, initial: SetupSnapshot):
        self._root = root
        self._store = store
        self.initial = initial
        self.recommendation = read_scheduling_recommendation()

    @classmethod
    def load(cls, root: Path):
        store = OnboardingStore(root)
        initial = store.load()
        return None if initial is None else cls(root, store, initial)

    def tool_unavailable_reason(self, key: str) -> str | None:
        spec = DEPENDENCIES[key]
        if self.initial.settings_error:
            return "Recover dependency preferences in Settings first."
        if getattr(self.initial.settings, spec.settings_field) is not None:
            return "Your configured tool path will be kept."
        state = managed_snapshot(self._root / "tools", key)
        if not state.allows(spec, ManagedOperation.INSTALL):
            return "Already installed." if state.installed and not state.blocked else "Manage this tool in Settings."
        return None

    def complete(self, directories: DirectoryPreferences, appearance: AppearancePreferences,
                 *, reset_limits: bool, tools: tuple[str, ...]) -> tuple[str, ...]:
        validate_directories(directories)
        if (len(set(tools)) != len(tools)
                or any(key not in DEPENDENCIES or self.tool_unavailable_reason(key) for key in tools)):
            raise ValidationError("A selected managed tool is no longer available for setup.")
        settings = replace(
            self.initial.settings, directories=directories,
            scheduling=self.recommendation.preferences if reset_limits else self.initial.settings.scheduling,
        )
        self._store.complete(self.initial, settings, appearance)
        return tools

    def skip(self) -> None:
        self._store.complete(self.initial, self.initial.settings, self.initial.appearance, skipped=True)
