import inspect
import unittest


class PostgresSecurityStateTests(unittest.TestCase):
    def test_token_denylist_has_no_file_or_process_cache(self):
        from backend.auth import token_denylist

        source = inspect.getsource(token_denylist)
        self.assertNotIn("revoked_tokens.json", source)
        self.assertNotIn("_cache", source)

    def test_rate_limiter_has_no_process_local_dictionary(self):
        from backend.auth import rate_limit

        source = inspect.getsource(rate_limit)
        self.assertNotIn("self._data", source)
        self.assertIn("PostgresLoginAttemptRepository", source)


if __name__ == "__main__":
    unittest.main()
