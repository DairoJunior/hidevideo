"""What the deployment documents have to keep agreeing about.

Three runbooks describe one deployment, and `docs/deployment.md` is the seam
between them: the order, the values that must match, the verification. A seam
document is only worth having if it cannot quietly fall behind the thing it
joins, so the checks here are the ones a reader would otherwise have to make by
hand across four files and two workflows.

Nothing here validates prose. Each check is a name that exists in two places and
has to exist in both.
"""

import ast
import re
import unittest
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DEPLOYMENT = REPO_ROOT / "docs" / "deployment.md"
GUIDE = REPO_ROOT / "docs" / "deployment-guide.html"
FLY_RUNBOOK = REPO_ROOT / "deploy" / "fly" / "README.md"
BEAM_RUNBOOK = REPO_ROOT / "deploy" / "beam" / "README.md"
EDGE_RUNBOOK = REPO_ROOT / "deploy" / "cloudflare" / "README.md"
MANIFEST = REPO_ROOT / "deploy" / "beam" / "deployments.py"
DEPLOY_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "deploy.yml"


def _deployment_names() -> list:
    """The six deployment names, read out of the manifest."""
    tree = ast.parse(MANIFEST.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and target.id == "DEPLOYMENTS":
                return [entry["name"] for entry in ast.literal_eval(node.value)]
    raise AssertionError("deploy/beam/deployments.py no longer defines DEPLOYMENTS")


class SeamDocumentTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue(DEPLOYMENT.exists(), "docs/deployment.md is missing")
        self.text = DEPLOYMENT.read_text(encoding="utf-8")

    def test_it_points_at_every_tier_it_claims_to_join(self):
        # A seam document that lost a tier would be worse than none: it reads as
        # complete either way.
        for runbook in (FLY_RUNBOOK, BEAM_RUNBOOK, EDGE_RUNBOOK):
            self.assertTrue(runbook.exists(), f"{runbook} is missing")
            reference = str(runbook.relative_to(REPO_ROOT))
            self.assertIn(reference, self.text, f"{reference} is not referenced")

    def test_every_repository_secret_the_deploy_needs_is_written_down(self):
        # These are the values a person has to put into GitHub by hand. One that
        # nobody knows to set is a deploy that fails at the step that needs it,
        # and the workflow is the only place they are currently named.
        workflow = DEPLOY_WORKFLOW.read_text(encoding="utf-8")
        used = set(re.findall(r"secrets\.([A-Z][A-Z0-9_]*)", workflow))
        self.assertTrue(used, "the deploy workflow no longer reads any secret")
        for secret in sorted(used):
            self.assertIn(
                secret, self.text,
                f"{secret} is required by the deploy workflow and absent from docs/deployment.md",
            )

    def test_the_values_that_must_match_are_all_named(self):
        # The table is the reason this file exists. Each of these is a value
        # that lives in two tiers and fails silently when they disagree, so
        # losing a row is losing the only place it is written down.
        for name in (
            "HIDEVIDEO_INTERNAL_API_TOKEN",
            "AUTH_SECRET_KEY",
            "TOTP_ENCRYPTION_KEY",
            "HIDEVIDEO_API_BASE_URL",
            "HIDEVIDEO_BEAM_TOKEN",
            "HIDEVIDEO_BUCKET_ORIGIN",
            "ADVERSARIAL_VIDEO_ALLOWED_ORIGINS",
            "HIDEVIDEO_MODEL_RELEASE",
            "HIDEVIDEO_TRUSTED_PROXIES",
        ):
            self.assertIn(name, self.text, f"{name} has to match across tiers and is not in the table")


class SetupGuideTests(unittest.TestCase):
    """The HTML walkthrough is a second document about one deployment.

    Two documents on one subject is how a contradiction gets written down, so
    the guide carries no value the reference does not: it sends a reader to
    `deployment.md` for the authority and to each tier's runbook for the
    detail, and it names the same secrets. What it adds is the order, drawn.
    """

    def setUp(self):
        self.assertTrue(GUIDE.exists(), "docs/deployment-guide.html is missing")
        self.text = GUIDE.read_text(encoding="utf-8")

    def test_it_sends_the_reader_to_the_reference_and_every_runbook(self):
        for reference in (
            "docs/deployment.md",
            "deploy/fly/README.md",
            "deploy/beam/README.md",
            "deploy/cloudflare/README.md",
        ):
            self.assertIn(reference, self.text, f"the guide does not point at {reference}")

    def test_it_names_the_same_repository_secrets(self):
        workflow = DEPLOY_WORKFLOW.read_text(encoding="utf-8")
        for secret in sorted(set(re.findall(r"secrets\.([A-Z][A-Z0-9_]*)", workflow))):
            self.assertIn(
                secret, self.text,
                f"{secret} is required by the deploy workflow and absent from the guide",
            )

    def test_it_is_a_self_contained_page(self):
        # The artifact runtime blocks every external host except Google Fonts,
        # and this file is also opened straight off disk from the repository.
        # Either way a CDN reference is a page that renders differently for the
        # next reader than it did for the one who wrote it.
        hosts = set(re.findall(r'(?:src|href)="https?://([^/"]+)', self.text))
        self.assertLessEqual(
            hosts, {"fonts.googleapis.com", "fonts.gstatic.com"},
            f"the guide loads from {sorted(hosts)}; inline it instead",
        )


class RunbookAgreementTests(unittest.TestCase):
    def test_the_control_plane_runbook_names_the_deployments_it_holds_urls_for(self):
        """The Fly secrets are six invoke URLs, and a deployment's name is baked
        into its URL — so the example the runbook shows has to be built from the
        names that are actually deployed. It showed four that were not, which is
        the kind of error that survives review and is found at 2am."""
        runbook = FLY_RUNBOOK.read_text(encoding="utf-8")
        for name in _deployment_names():
            self.assertIn(
                name, runbook,
                f"deploy/fly/README.md does not mention {name}; its example URLs "
                "are then names that do not exist",
            )


class EdgeBuildTests(unittest.TestCase):
    def test_the_fly_rollout_proves_direct_api_access_is_refused(self):
        """The edge-auth setting fails open, so reachability is not evidence
        that it was configured. The deploy must probe the origin hostname and
        require the middleware's refusal before the edge rollout can proceed.
        """
        workflow = yaml.safe_load(DEPLOY_WORKFLOW.read_text(encoding="utf-8"))
        deploy_steps = workflow["jobs"]["deploy"]["steps"]
        probes = [
            step.get("run", "")
            for step in deploy_steps
            if "api/config-schema" in step.get("run", "")
        ]
        self.assertEqual(len(probes), 1, "the Fly deploy must have exactly one direct API probe")
        self.assertIn(
            'test "$code" = "403"', probes[0],
            "the direct Fly API probe does not require the edge middleware's 403",
        )

    def test_the_published_spa_is_built_with_the_bucket_in_its_policy(self):
        """`emit-headers.mjs` puts HIDEVIDEO_BUCKET_ORIGIN into the built CSP's
        img-src, media-src and connect-src. Unset means same-origin only —
        correct for a local build whose uploads go through the API, and wrong for
        production, where the browser PUTs parts straight to the bucket and reads
        previews from it.

        This is the failure mode the whole suite is bad at: the deploy succeeds,
        every status-code check in the workflow passes, and the app cannot upload
        because the browser is enforcing a policy that does not name the bucket.
        """
        # The step, not the file: a mention anywhere in the workflow — a
        # comment, another job — would satisfy a substring check while the build
        # step still ran without it.
        workflow = yaml.safe_load(DEPLOY_WORKFLOW.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["edge"]["steps"]
        build = [step for step in steps if "npm run verify" in step.get("run", "")]
        self.assertEqual(
            len(build), 1, "the edge job no longer has exactly one step that builds the export"
        )
        declared = build[0].get("run", "") + " " + " ".join(build[0].get("env", {}) or {})
        self.assertIn(
            "HIDEVIDEO_BUCKET_ORIGIN", declared,
            "the edge job builds the SPA without a bucket origin, so the "
            "published CSP blocks direct upload and previews",
        )
        emitter = (REPO_ROOT / "webapp" / "scripts" / "emit-headers.mjs").read_text(encoding="utf-8")
        self.assertIn(
            "HIDEVIDEO_BUCKET_ORIGIN", emitter,
            "the build no longer reads that variable, so setting it in CI is a no-op",
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
