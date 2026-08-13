import inspect
import unittest
from unittest.mock import patch


class AuthHasNoJsonFallbackTests(unittest.TestCase):
    def tearDown(self):
        from backend.auth import dependencies

        dependencies._repository = None

    def test_repository_selection_never_constructs_file_repository(self):
        from backend.auth import dependencies

        sentinel_database = object()
        with patch.object(dependencies, "get_database", return_value=sentinel_database), patch.object(
            dependencies, "PostgresUserRepository", return_value="postgres-repository"
        ) as repository:
            selected = dependencies.get_user_repository()

        self.assertEqual(selected, "postgres-repository")
        repository.assert_called_once_with(sentinel_database)

    def test_runtime_dependencies_do_not_reference_users_json(self):
        from backend.auth import dependencies

        source = inspect.getsource(dependencies)
        self.assertNotIn("FileUserRepository", source)
        self.assertNotIn("users.json", source)


if __name__ == "__main__":
    unittest.main()
