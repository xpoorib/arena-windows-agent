import unittest

from windows_agent.vmcheck import check_environment


class VmCheckTests(unittest.TestCase):
    def test_report_shape(self):
        report = check_environment()
        for key in (
            "platform", "cpu_count", "ram_gb", "free_disk_gb",
            "kvm_device_present", "hypervisors_found",
            "can_run_windows11_vm_here", "blockers",
        ):
            self.assertIn(key, report)
        self.assertIsInstance(report["can_run_windows11_vm_here"], bool)
        self.assertIsInstance(report["blockers"], list)
        # Consistency: can_run iff no blockers.
        self.assertEqual(report["can_run_windows11_vm_here"], not report["blockers"])


if __name__ == "__main__":
    unittest.main()
