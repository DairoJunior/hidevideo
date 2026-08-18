import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class DockerContextTests(unittest.TestCase):
    def test_docker_context_excludes_git_worktrees(self):
        dockerignore = (ROOT / ".dockerignore").read_text(encoding="utf-8")
        ignored = {
            line.strip().rstrip("/")
            for line in dockerignore.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        }
        self.assertIn(".worktrees", ignored)


if __name__ == "__main__":
    unittest.main()
