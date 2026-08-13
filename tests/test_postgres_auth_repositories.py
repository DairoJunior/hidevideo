import os
import unittest
import uuid
from unittest.mock import patch

from cryptography.fernet import Fernet


class PostgresUserRepositoryTests(unittest.TestCase):
    def test_totp_secret_is_encrypted_and_round_trips(self):
        from backend.auth.postgres_user_repository import _decrypt_totp, _encrypt_totp

        key = Fernet.generate_key().decode("ascii")
        with patch.dict(os.environ, {"TOTP_ENCRYPTION_KEY": key}):
            encrypted = _encrypt_totp("JBSWY3DPEHPK3PXP")
            decrypted = _decrypt_totp(encrypted)

        self.assertNotIn(b"JBSWY3DPEHPK3PXP", encrypted)
        self.assertEqual(decrypted, "JBSWY3DPEHPK3PXP")

    def test_invalid_user_identifier_is_rejected(self):
        from backend.auth.postgres_user_repository import _as_uuid

        with self.assertRaisesRegex(ValueError, "Invalid user UUID"):
            _as_uuid("not-a-uuid")

    def test_valid_user_identifier_is_preserved(self):
        from backend.auth.postgres_user_repository import _as_uuid

        value = uuid.uuid4()
        self.assertEqual(_as_uuid(str(value)), value)


if __name__ == "__main__":
    unittest.main()
