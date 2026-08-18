import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


class RecordingRunner:
    def __init__(self):
        self.commands = []

    def __call__(self, command, **kwargs):
        self.commands.append((command, kwargs))
        return subprocess.CompletedProcess(command, 0)


class LocalLifecycleTests(unittest.TestCase):
    def test_cli_can_be_executed_directly_from_repository_root(self):
        result = subprocess.run(
            [sys.executable, "scripts/hidevideo_local.py", "--help"],
            check=False,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_compose_command_always_uses_local_files(self):
        from scripts.hidevideo_local import compose_command

        self.assertEqual(
            compose_command("up", "-d"),
            [
                "docker-compose",
                "--env-file",
                ".env.local",
                "-f",
                "compose.local.yml",
                "up",
                "-d",
            ],
        )

    def test_stop_never_deletes_volumes(self):
        from scripts.hidevideo_local import stop_local

        runner = RecordingRunner()
        stop_local(runner=runner)
        command = runner.commands[0][0]
        self.assertNotIn("-v", command)
        self.assertNotIn("--volumes", command)
        self.assertEqual(command[-2:], ["down", "--remove-orphans"])

    def test_start_builds_current_image_then_migrates_before_starting_web(self):
        from scripts.hidevideo_local import start_local

        runner = RecordingRunner()
        with tempfile.TemporaryDirectory() as temp_dir:
            env_file = Path(temp_dir) / ".env.local"
            env_file.write_text("HIDEVIDEO_ENVIRONMENT=local\n", encoding="utf-8")
            start_local(runner=runner, env_file=env_file, compose_file=Path("compose.local.yml"))
        commands = [entry[0] for entry in runner.commands]
        build = next(i for i, command in enumerate(commands) if "build" in command)
        migration = next(i for i, command in enumerate(commands) if "alembic" in command)
        web_start = next(
            i
            for i, command in enumerate(commands)
            if "up" in command and command[-1] == "local-web"
        )
        self.assertLess(build, migration)
        self.assertLess(migration, web_start)
        self.assertTrue(all(kwargs.get("check") is True for _, kwargs in runner.commands))

    def test_health_verification_accepts_only_loopback(self):
        from scripts.hidevideo_local import validate_local_health_url

        self.assertEqual(
            validate_local_health_url("http://127.0.0.1:8000/health/ready"),
            "http://127.0.0.1:8000/health/ready",
        )
        with self.assertRaisesRegex(ValueError, "loopback"):
            validate_local_health_url("https://hidevideo.pro/health/ready")


if __name__ == "__main__":
    unittest.main()
