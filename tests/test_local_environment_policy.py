import unittest


def local_environment(**overrides):
    values = {
        "HIDEVIDEO_ENVIRONMENT": "local",
        "DATABASE_URL": "postgresql+psycopg://local:password@local-db:5432/hidevideo",
        "MIGRATION_DATABASE_URL": "postgresql+psycopg://local:password@local-db:5432/hidevideo",
        "R2_ENDPOINT_URL": "http://local-object-store:9000",
        "R2_BUCKET": "hidevideo-local",
        "PUBLIC_BASE_URL": "http://127.0.0.1:8000",
        "ADVERSARIAL_VIDEO_ALLOWED_ORIGINS": "http://127.0.0.1:8000,http://localhost:8000",
        "ADVERSARIAL_VIDEO_ALLOWED_HOSTS": "127.0.0.1,localhost",
        "AUTH_COOKIE_SECURE": "0",
        "HIDEVIDEO_DISTRIBUTED_WORKERS": "0",
        "HIDEVIDEO_DIRECT_R2_UPLOAD": "0",
        "HIDEVIDEO_DESKTOP_PAIRING": "0",
    }
    values.update(overrides)
    return values


def self_hosted_environment(**overrides):
    values = {
        "HIDEVIDEO_ENVIRONMENT": "local",
        "HIDEVIDEO_SELF_HOSTED_PROCESSING": "1",
        "DATABASE_URL": "postgresql+psycopg://local:password@local-db:5432/hidevideo",
        "MIGRATION_DATABASE_URL": "postgresql+psycopg://local:password@local-db:5432/hidevideo",
        "PUBLIC_BASE_URL": "http://127.0.0.1:8000",
        "ADVERSARIAL_VIDEO_ALLOWED_ORIGINS": "http://127.0.0.1:8000,http://localhost:8000",
        "ADVERSARIAL_VIDEO_ALLOWED_HOSTS": "127.0.0.1,localhost",
        "AUTH_COOKIE_SECURE": "0",
        "HIDEVIDEO_DISTRIBUTED_WORKERS": "0",
        "HIDEVIDEO_DIRECT_R2_UPLOAD": "0",
        "HIDEVIDEO_DESKTOP_PAIRING": "0",
        "OBJECT_STORAGE_BACKEND": "disk",
    }
    values.update(overrides)
    return values


class LocalEnvironmentPolicyTests(unittest.TestCase):
    def test_local_environment_accepts_only_local_resources(self):
        from backend.environment_policy import validate_environment

        validate_environment(local_environment())

    def test_local_environment_accepts_expected_internal_proxy_aliases(self):
        from backend.environment_policy import validate_environment

        validate_environment(
            local_environment(
                ADVERSARIAL_VIDEO_ALLOWED_HOSTS=(
                    "127.0.0.1,localhost,local-web,hidevideo-hv5-local"
                )
            )
        )

    def test_self_hosted_environment_accepts_embedded_executor_and_disk_storage(self):
        from backend.environment_policy import validate_environment

        validate_environment(self_hosted_environment())

    def test_self_hosted_environment_rejects_incompatible_processing_topology(self):
        from backend.environment_policy import EnvironmentIsolationError, validate_environment

        cases = [
            ("HIDEVIDEO_DISTRIBUTED_WORKERS", "1"),
            ("HIDEVIDEO_DIRECT_R2_UPLOAD", "1"),
            ("OBJECT_STORAGE_BACKEND", "s3-local"),
            ("R2_ENDPOINT_URL", "http://local-object-store:9000"),
        ]
        for name, value in cases:
            with self.subTest(name=name):
                with self.assertRaisesRegex(EnvironmentIsolationError, name):
                    validate_environment(self_hosted_environment(**{name: value}))

    def test_non_local_environment_is_not_subject_to_local_policy(self):
        from backend.environment_policy import validate_environment

        validate_environment(
            {
                "HIDEVIDEO_ENVIRONMENT": "production",
                "DATABASE_URL": "postgresql://user@remote.example/db",
                "R2_ENDPOINT_URL": "https://account.r2.cloudflarestorage.com",
                "PUBLIC_BASE_URL": "https://hidevideo.pro",
            }
        )

    def test_local_environment_rejects_supabase_without_leaking_value(self):
        from backend.environment_policy import EnvironmentIsolationError, validate_environment

        secret_url = "postgresql://secret-value@aws.pooler.supabase.com/db"
        with self.assertRaises(EnvironmentIsolationError) as raised:
            validate_environment(local_environment(DATABASE_URL=secret_url))
        self.assertIn("DATABASE_URL", str(raised.exception))
        self.assertNotIn("secret-value", str(raised.exception))

    def test_local_environment_rejects_production_capabilities(self):
        from backend.environment_policy import EnvironmentIsolationError, validate_environment

        cases = [
            ("MIGRATION_DATABASE_URL", "postgresql://user@db.example.com/hidevideo"),
            ("R2_ENDPOINT_URL", "https://account.r2.cloudflarestorage.com"),
            ("R2_BUCKET", "hidevideo-media"),
            ("PUBLIC_BASE_URL", "https://hidevideo.pro"),
            ("ADVERSARIAL_VIDEO_ALLOWED_ORIGINS", "https://hidevideo.pro"),
            ("ADVERSARIAL_VIDEO_ALLOWED_HOSTS", "hidevideo.pro"),
            ("AUTH_COOKIE_SECURE", "1"),
            ("HIDEVIDEO_DISTRIBUTED_WORKERS", "1"),
            ("HIDEVIDEO_DIRECT_R2_UPLOAD", "1"),
            ("HIDEVIDEO_DESKTOP_PAIRING", "1"),
        ]
        for name, value in cases:
            with self.subTest(name=name):
                with self.assertRaisesRegex(EnvironmentIsolationError, name):
                    validate_environment(local_environment(**{name: value}))


if __name__ == "__main__":
    unittest.main()
