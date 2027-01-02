"""The hardware-based preset is bounded, conservative, and independent of I/O."""

import unittest
from unittest.mock import patch, Mock

from xenon.features.settings.application import recommendations
from xenon.infrastructure.tasks import hardware
from xenon.shared.tasks.preferences import SchedulingPreferences, validate_scheduling
from xenon.shared.tasks.recommendations import GIB, HardwareCapacity, recommend_scheduling


class TestSchedulingRecommendations(unittest.TestCase):
    def test_capacity_presets(self):
        for cpu, ram, downloads, processing in (
            (1, 64, 1, 1),
            (32, 3, 1, 1),
            (2, 16, 2, 1),
            (32, 6, 2, 1),
            (4, 7, 3, 1),
            (8, 14, 4, 2),
            (16, 16, 4, 2),
            (8, 32, 4, 2),
            (16, 28, 6, 3),
            (128, 256, 6, 3),
        ):
            with self.subTest(cpu=cpu, ram=ram):
                preset = recommend_scheduling(HardwareCapacity(cpu, ram * GIB))
                validate_scheduling(preset)
                self.assertEqual(preset.max_concurrent_downloads, downloads)
                self.assertEqual(preset.max_concurrent_processing, processing)
                self.assertEqual(preset.max_concurrent_conversions, processing)
                self.assertEqual(preset.max_concurrent_editor_exports, min(processing, 2))
                self.assertEqual(preset.max_concurrent_image_exports, min(processing, 2))

    def test_missing_or_invalid_information_never_raises_limits(self):
        for cpu, ram in ((None, None), (128, None), (None, 256 * GIB), (0, -1), (True, 32 * GIB)):
            with self.subTest(cpu=cpu, ram=ram):
                self.assertEqual(recommend_scheduling(HardwareCapacity(cpu, ram)), SchedulingPreferences())
        self.assertEqual(recommend_scheduling(HardwareCapacity(1, None)).max_concurrent_downloads, 1)

    def test_recommendation_reads_capacity_once(self):
        capacity = HardwareCapacity(8, 15 * GIB)
        with patch.object(recommendations, "detect_task_hardware", return_value=capacity) as detect:
            result = recommendations.read_scheduling_recommendation()
        detect.assert_called_once_with()
        self.assertEqual(result.hardware, capacity)
        self.assertEqual(result.preferences, recommend_scheduling(capacity))

    def test_cpu_count_prefers_process_affinity(self):
        with patch.object(hardware.os, "process_cpu_count", return_value=4), \
                patch.object(hardware.os, "cpu_count", return_value=64) as system:
            self.assertEqual(hardware._logical_processors(), 4)
            system.assert_not_called()

    def test_cpu_count_fallback(self):
        with patch.object(hardware.os, "process_cpu_count", side_effect=OSError), \
                patch.object(hardware.os, "cpu_count", return_value=8):
            self.assertEqual(hardware._logical_processors(), 8)
        with patch.object(hardware.os, "process_cpu_count", return_value=None), \
                patch.object(hardware.os, "cpu_count", return_value=None):
            self.assertIsNone(hardware._logical_processors())

    def test_windows_memory_status_uses_total_physical_memory(self):
        def get_status(pointer):
            status = hardware.ctypes.cast(pointer, hardware.ctypes.POINTER(hardware._MemoryStatusEx)).contents
            self.assertEqual(status.dwLength, hardware.ctypes.sizeof(status))
            status.ullTotalPhys = 30 * GIB
            status.ullAvailPhys = 2 * GIB
            return 1

        native = Mock()
        native.GlobalMemoryStatusEx.side_effect = get_status
        with patch.object(hardware.sys, "platform", "win32"), \
                patch.object(hardware.ctypes, "WinDLL", return_value=native, create=True):
            self.assertEqual(hardware._windows_total_memory(), 30 * GIB)
        native.GlobalMemoryStatusEx.assert_called_once()

    def test_windows_memory_failure_is_unknown(self):
        with patch.object(hardware.sys, "platform", "win32"), \
                patch.object(hardware.ctypes, "WinDLL", side_effect=OSError, create=True):
            self.assertIsNone(hardware._windows_total_memory())
        native = Mock()
        native.GlobalMemoryStatusEx.return_value = 0
        with patch.object(hardware.sys, "platform", "win32"), \
                patch.object(hardware.ctypes, "WinDLL", return_value=native, create=True):
            self.assertIsNone(hardware._windows_total_memory())

    @unittest.skipUnless(hardware.sys.platform == "win32", "Native Windows hardware query")
    def test_native_windows_memory(self):
        self.assertGreater(hardware.detect_task_hardware().physical_memory_bytes, 0)
