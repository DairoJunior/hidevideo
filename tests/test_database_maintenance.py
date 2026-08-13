import unittest


class _Database:
    def __init__(self, ready):
        self.ready = ready
        self.calls = 0

    def check_ready(self):
        from backend.persistence.database import DatabaseReadiness

        self.calls += 1
        return DatabaseReadiness(self.ready, "ready" if self.ready else "database_unreachable")


class DatabaseMaintenanceTests(unittest.TestCase):
    def test_unavailable_database_enters_security_maintenance(self):
        from backend.persistence.maintenance import MaintenanceController

        controller = MaintenanceController(_Database(False), cache_seconds=0)
        self.assertTrue(controller.active())
        self.assertIn("manutenção de segurança", controller.message.lower())

    def test_health_paths_are_never_blocked_by_maintenance(self):
        from backend.persistence.maintenance import is_maintenance_exempt

        self.assertTrue(is_maintenance_exempt("/health/live"))
        self.assertTrue(is_maintenance_exempt("/health/ready"))
        self.assertFalse(is_maintenance_exempt("/login"))


if __name__ == "__main__":
    unittest.main()
