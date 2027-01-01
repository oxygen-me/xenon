"""Pure scheduler admission policy tests."""

from dataclasses import replace
import unittest

from xenon.shared.tasks.models import Task, TaskStatus
from xenon.shared.tasks.preferences import SchedulingPreferences
from xenon.shared.tasks.scheduling import TaskAdmission, TaskCategory as Category


class TestTaskAdmission(unittest.TestCase):
    def test_queued_lifecycle(self):
        task = Task("waiting")
        task.queue()
        self.assertIs(task.status, TaskStatus.QUEUED)
        self.assertIsNone(task.started_at)
        task.request_cancellation()
        self.assertIs(task.status, TaskStatus.CANCELLED)
        self.assertIsNone(task.started_at)
        self.assertIsNotNone(task.finished_at)

    def test_downloads_share_limit_and_media_also_uses_processing(self):
        admission = TaskAdmission(SchedulingPreferences())
        admission.admit("direct", Category.DIRECT_DOWNLOAD)
        admission.admit("media", Category.MEDIA_DOWNLOAD)
        for category in (Category.DIRECT_DOWNLOAD, Category.MEDIA_DOWNLOAD,
                         Category.CONVERSION, Category.EDITOR_EXPORT, Category.IMAGE_EXPORT):
            self.assertFalse(admission.can_admit(category))
        self.assertTrue(admission.can_admit(Category.PROBE))
        self.assertTrue(admission.can_admit(Category.MEDIA_EXTRACTION))
        admission.release("media")
        self.assertTrue(admission.can_admit(Category.CONVERSION))

    def test_processing_cap_overrides_larger_category_limits(self):
        preferences = SchedulingPreferences(max_concurrent_conversions=5,
                                           max_concurrent_processing=2)
        admission = TaskAdmission(preferences)
        admission.admit("one", Category.CONVERSION)
        admission.admit("two", Category.EDITOR_EXPORT)
        self.assertFalse(admission.can_admit(Category.CONVERSION))
        self.assertFalse(admission.can_admit(Category.MEDIA_DOWNLOAD))
        self.assertTrue(admission.can_admit(Category.DIRECT_DOWNLOAD))

    def test_category_caps_even_with_available_global_budget(self):
        admission = TaskAdmission(SchedulingPreferences(max_concurrent_processing=4))
        admission.admit("one", Category.CONVERSION)
        self.assertFalse(admission.can_admit(Category.CONVERSION))
        self.assertTrue(admission.can_admit(Category.EDITOR_EXPORT))

    def test_smaller_limit_keeps_existing_reservations(self):
        preferences = SchedulingPreferences(max_concurrent_conversions=3,
                                           max_concurrent_processing=3)
        admission = TaskAdmission(preferences)
        admission.admit("one", Category.CONVERSION)
        admission.admit("two", Category.CONVERSION)
        admission.set_preferences(replace(preferences, max_concurrent_processing=1))
        self.assertFalse(admission.can_admit(Category.CONVERSION))
        admission.release("one")
        self.assertFalse(admission.can_admit(Category.CONVERSION))
        admission.release("two")
        self.assertTrue(admission.can_admit(Category.CONVERSION))

    def test_auxiliary_lanes_are_bounded_and_independent(self):
        admission = TaskAdmission(SchedulingPreferences())
        for category in (Category.GENERAL, Category.MEDIA_EXTRACTION, Category.PROBE):
            for index in range(2):
                admission.admit(f"{category.name}-{index}", category)
            self.assertFalse(admission.can_admit(category))
        self.assertTrue(admission.can_admit(Category.CONVERSION))
        self.assertTrue(admission.can_admit(Category.DIRECT_DOWNLOAD))

    def test_explicit_thread_cap_overrides_available_category_slots(self):
        admission = TaskAdmission(SchedulingPreferences(), max_threads=1)
        admission.admit("one", Category.PROBE)
        self.assertFalse(admission.can_admit(Category.CONVERSION))
        with self.assertRaises(RuntimeError):
            admission.admit("two", Category.CONVERSION)
        admission.release("one")
        self.assertTrue(admission.can_admit(Category.CONVERSION))
