import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class GpuWorkerContainerServiceTests(unittest.TestCase):
    def test_gpu_video_runbook_documents_runtime_database_and_verified_tls(self):
        runbook = (ROOT / "docs/gpu-video-worker-runbook.md").read_text()

        self.assertIn("`DATABASE_URL`", runbook)
        self.assertNotIn("AUTH_DB_URL", runbook)
        self.assertIn("`sslmode=verify-full`", runbook)
        self.assertIn("`PGSSLROOTCERT`", runbook)

    def test_gpu_video_runbook_keeps_model_readiness_exclusive_to_model_lab(self):
        runbook = (ROOT / "docs/gpu-video-worker-runbook.md").read_text()
        model_heading = "## Prontidão de modelos: somente `model-lab`"
        self.assertIn(model_heading, runbook)
        gpu_setup, model_setup = runbook.split(model_heading, 1)

        self.assertIn("HV2/HV7 não dependem de manifesto ou prontidão de modelos", gpu_setup)
        for setting in ("ADVERSARIAL_VIDEO_MODEL_DIR", "MODEL_MANIFEST_PATH", "MODEL_OFFLINE_REQUIRED=1"):
            self.assertNotIn(setting, gpu_setup)
            self.assertIn(f"`{setting}`", model_setup)
        self.assertIn("Uma falha de prontidão impede claims de `model-lab`", model_setup)

    def test_web_and_tunnel_are_private_separate_services(self):
        web = (ROOT / "deploy/systemd/hidevideo-web-container.service").read_text()
        tunnel = (ROOT / "deploy/systemd/hidevideo-tunnel-container.service").read_text()
        installer = (ROOT / "deploy/install-container-edge.sh").read_text()
        configurator = (ROOT / "deploy/configure-container-tunnel-token.sh").read_text()

        self.assertIn("--publish 127.0.0.1:8000:8000", web)
        self.assertNotIn("0.0.0.0:8000", web)
        self.assertIn("--read-only", web)
        self.assertIn("--cap-drop ALL", web)
        self.assertIn("/opt/hidevideo/secrets/web.env", web)
        self.assertIn("--network host", tunnel)
        self.assertIn("--url http://localhost:8000", tunnel)
        self.assertNotIn("--publish", tunnel)
        self.assertIn("/opt/hidevideo/secrets/tunnel.env", tunnel)
        self.assertIn("127.0.0.1:8000", installer)
        self.assertIn("read -r -s", configurator)
        self.assertIn("TUNNEL_TOKEN=", configurator)
        self.assertIn("install -m 0600", configurator)
        self.assertNotIn("set -x", configurator)
        self.assertNotIn("systemctl enable --now", installer)

    def test_worker_service_is_private_bounded_and_hardened(self):
        unit = (ROOT / "deploy/systemd/hidevideo-gpu-worker-container.service").read_text()
        self.assertIn("--gpus", unit)
        self.assertIn("--network bridge", unit)
        self.assertNotIn("--publish", unit)
        self.assertNotIn("-p ", unit)
        self.assertIn("--read-only", unit)
        self.assertIn("--cap-drop ALL", unit)
        self.assertIn("no-new-privileges:true", unit)
        self.assertIn("--memory 48g", unit)
        self.assertIn("--pids-limit 1024", unit)
        self.assertIn("/opt/hidevideo/secrets/worker.env", unit)
        self.assertIn("prod-ca-2021.crt:ro", unit)
        self.assertIn("Restart=always", unit)

    def test_installer_does_not_start_worker_before_credentials_exist(self):
        installer = (ROOT / "deploy/install-container-worker.sh").read_text()
        self.assertIn("install -m 0600", installer)
        self.assertIn("systemctl daemon-reload", installer)
        self.assertNotIn("systemctl enable --now", installer)

    def test_secure_configurator_validates_and_writes_secrets_atomically(self):
        configurator = (ROOT / "deploy/configure-container-worker-secrets.sh").read_text()
        self.assertIn("umask 077", configurator)
        self.assertIn("read -r -s", configurator)
        self.assertIn("DATABASE_URL=", configurator)
        self.assertIn("postgres://", configurator)
        self.assertIn("postgresql://${database_url#postgres://}", configurator)
        self.assertIn("postgresql+psycopg://${database_url#postgresql://}", configurator)
        self.assertIn("127.0.0.1", configurator)
        self.assertIn("localhost", configurator)
        self.assertIn("sslmode=verify-full", configurator)
        self.assertIn("sslrootcert=/opt/hidevideo/secrets/prod-ca-2021.crt", configurator)
        self.assertIn("PGSSLROOTCERT=/opt/hidevideo/secrets/prod-ca-2021.crt", configurator)
        self.assertIn("r2.cloudflarestorage.com", configurator)
        self.assertIn("r2_bucket=${r2_bucket:-hidevideo-media}", configurator)
        self.assertIn("printf 'R2_BUCKET=%s", configurator)
        self.assertIn("install -m 0600", configurator)
        self.assertNotIn("set -x", configurator)

    def test_installer_installs_secure_configurator_without_running_it(self):
        installer = (ROOT / "deploy/install-container-worker.sh").read_text()
        self.assertIn("configure-container-worker-secrets.sh", installer)
        self.assertIn("/usr/local/sbin/hidevideo-configure-worker", installer)
        self.assertEqual(installer.count("/usr/local/sbin/hidevideo-configure-worker"), 1)

    def test_database_url_repair_encodes_password_and_preserves_other_secrets(self):
        repair = (ROOT / "deploy/repair-container-worker-database-url.sh").read_text()
        self.assertIn("read -r -s", repair)
        self.assertIn("quote(sys.stdin.read(), safe=\"\")", repair)
        self.assertIn("postgres.fgivfgmkvehocjgweckz", repair)
        self.assertIn("aws-0-us-west-2.pooler.supabase.com:5432/postgres", repair)
        self.assertIn("grep -v '^DATABASE_URL='", repair)
        self.assertIn("install -m 0600", repair)
        self.assertNotIn("set -x", repair)

    def test_r2_repair_fixes_scope_and_rejects_shifted_credentials(self):
        repair = (ROOT / "deploy/repair-container-worker-r2.sh").read_text()
        self.assertIn("read -r -s", repair)
        self.assertIn("{32}", repair)
        self.assertIn("{64}", repair)
        self.assertIn("R2_BUCKET=hidevideo-media", repair)
        self.assertIn("d3bc586cacbb653ce326eec4c213ba02.r2.cloudflarestorage.com", repair)
        self.assertIn("grep -v '^R2_'", repair)
        self.assertIn("install -m 0600", repair)
        self.assertNotIn("set -x", repair)


if __name__ == "__main__":
    unittest.main()
