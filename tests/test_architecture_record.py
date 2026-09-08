"""What `docs/architecture/architecture-of-record.md` must keep true.

A document of record earns its authority by being correct, and loses it the
first time a reader checks one of its numbers and finds the code says something
else. That has already happened to this repository's previous architecture
document, which is now marked historical partly because its Alembic revision,
its worker platform and its frontend had all moved on underneath it.

So the checkable half is checked. Not the prose — no test can hold that — but
every table in it that restates a value the code owns: the schema revision, the
six Runpod deployments, the module-to-pool routing, the reconciler's grace
periods, the limits, and the counts. Each of those is a claim about a file in
this repository, and each is read out of that file here rather than trusted.

The same technique as `tests/test_deployment_docs.py` and
`tests/test_cloudflare_edge.py`, for the same reason: the alternative is finding
out from somebody who believed the document.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

RECORD = Path("docs/architecture/architecture-of-record.md")
CONFIG_GO = Path("go/internal/config/config.go")
PROCESS_GO = Path("go/internal/httpapi/process.go")
DEPLOYMENTS = Path("deploy/runpod/deployments.py")
MIGRATIONS = Path("backend/persistence/migrations/versions")
GO_INTERNAL = Path("go/internal")
HTTPAPI = Path("go/internal/httpapi")


def go_constants() -> dict:
    """Every `defaultX = <int>` in the control plane's config.

    These are the numbers the document tabulates. Read as text because the
    alternative is running Go from a Python test to ask it.
    """
    values = {}
    # Line by line, because a pattern spanning newlines swallows the next
    # constant's name into this one's expression.
    for line in CONFIG_GO.read_text(encoding="utf-8").splitlines():
        match = re.match(r"\s*(default\w+)\s*=\s*(\d+(?:\s*\*\s*\d+)*)\s*(?://.*)?$", line)
        if not match:
            continue
        # `16 * 1024 * 1024` is the only arithmetic among them.
        product = 1
        for factor in match.group(2).split("*"):
            product *= int(factor.strip())
        values[match.group(1)] = product
    return values


class ArchitectureRecordTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = RECORD.read_text(encoding="utf-8")
        cls.constants = go_constants()

    # -- it has to point somewhere real ------------------------------------

    def test_every_document_it_defers_to_exists(self):
        # The record's whole design is that it defines nothing and links to the
        # five documents that do. A dead link there is worse than a missing
        # section: the reader is told the answer exists somewhere it does not.
        for target in re.findall(r"\]\((?!https?:)([^)#]+)\)", self.text):
            with self.subTest(link=target):
                self.assertTrue(
                    (RECORD.parent / target).resolve().exists(),
                    f"{target} does not exist relative to {RECORD.parent}",
                )

    def test_the_runbooks_it_names_are_where_it_says(self):
        for path in ("deploy/fly/README.md", "deploy/runpod/README.md",
                     "deploy/cloudflare/README.md"):
            with self.subTest(path=path):
                self.assertIn(path, self.text)
                self.assertTrue(Path(path).is_file())

    # -- the schema --------------------------------------------------------

    def test_the_revision_it_names_is_the_one_the_build_expects(self):
        # Both tiers 503 on a revision they disagree with, so this number is the
        # difference between "not started yet" and "broken" for whoever is
        # reading the document at the time.
        expected = re.search(r'ExpectedRevision = "(\d+)"', CONFIG_GO.read_text(encoding="utf-8"))
        self.assertIsNotNone(expected)
        self.assertIn(f"head **{expected.group(1)}**", self.text)

    def test_the_migration_count_is_the_number_of_migrations(self):
        count = len([p for p in MIGRATIONS.glob("0*.py")])
        self.assertIn(f"{_words(count)} migrations", self.text)

    # -- the tiers ---------------------------------------------------------

    def test_every_beam_deployment_is_in_the_table(self):
        # Six deployments across three apps, and the join between a handler, its
        # deployment and the variable its URL goes into exists in exactly one
        # place. A table that lists five of them is a reader who never creates
        # the sixth.
        manifest = DEPLOYMENTS.read_text(encoding="utf-8")
        names = re.findall(r'"name":\s*"([^"]+)"', manifest)
        handlers = re.findall(r'"handler":\s*"([^"]+)"', manifest)
        self.assertTrue(names)
        for name in names:
            with self.subTest(deployment=name):
                self.assertIn(name, self.text)
        for handler in handlers:
            with self.subTest(handler=handler):
                self.assertIn(handler, self.text)

    def test_the_module_table_routes_each_module_to_the_pool_that_runs_it(self):
        body = PROCESS_GO.read_text(encoding="utf-8")
        body = body[body.index("var poolByModule = map[string]string{"):]
        pools = dict(re.findall(r'"(\w+)":\s*"(\w+)"', body[: body.index("}")]))
        self.assertTrue(pools)
        for module, pool in pools.items():
            with self.subTest(module=module):
                row = re.search(rf"^\|\s*`{module}`\s*\|\s*(\w+)\s*\|", self.text, re.M)
                self.assertIsNotNone(row, f"{module} has no row in the module table")
                self.assertEqual(row.group(1), pool)

    def test_the_go_package_count_is_the_number_of_packages(self):
        packages = [p for p in GO_INTERNAL.iterdir() if p.is_dir()]
        self.assertIn(f"{_words(len(packages))} packages", self.text)

    def test_the_internal_callback_count_is_the_number_registered(self):
        # "The eight worker callbacks" is load-bearing prose: it is the set the
        # edge deliberately does not route, and a ninth that nobody counted is a
        # state-changing route somebody may publish by accident.
        registered = 0
        for path in HTTPAPI.glob("internal_*.go"):
            registered += len(re.findall(r'mux\.Handle\("POST /internal', path.read_text(encoding="utf-8")))
        self.assertGreater(registered, 0)
        self.assertIn(f"{_words(registered)} worker callbacks", self.text)
        self.assertIn(f"{_words(registered)} `/internal/*`", self.text)

    # -- the numbers -------------------------------------------------------

    def test_the_reconciler_grace_periods_are_the_defaults(self):
        for label, constant in (
            ("`pending`", "defaultPendingTimeout"),
            ("`queued`", "defaultQueuedTimeout"),
            ("`processing`", "defaultProcessingTimeout"),
            ("Validation", "defaultValidationTimeout"),
            # Media tasks reuse the queued grace rather than having their own.
            ("Media tasks", "defaultQueuedTimeout"),
        ):
            with self.subTest(sweep=label):
                row = re.search(rf"^\|\s*{re.escape(label)}\s*\|\s*(\d+) s\s*\|", self.text, re.M)
                self.assertIsNotNone(row, f"{label} has no row in the reconciler table")
                self.assertEqual(int(row.group(1)), self.constants[constant])

    def test_the_limits_table_carries_the_values_the_code_applies(self):
        for label, constant, unit in (
            ("Video size", "defaultMaxVideoMB", "MB"),
            ("Image size", "defaultMaxImageMB", "MB"),
            ("Active jobs per user", "defaultMaxActivePerUser", ""),
            ("Pending jobs, globally", "defaultMaxPendingGlobal", ""),
            ("Incomplete uploads per user", "defaultMaxIncomplete", ""),
            ("Stored bytes per user", "defaultMaxStorageMB", "MB"),
            ("Upload retention", "defaultUploadRetentionH", "h"),
            ("Presigned URL lifetime", "defaultURLTTLSeconds", "s"),
        ):
            with self.subTest(limit=label):
                row = re.search(rf"^\|\s*{re.escape(label)}\s*\|\s*([\d ]+)\s*{unit}\s*\|",
                                self.text, re.M)
                self.assertIsNotNone(row, f"{label} has no row in the limits table")
                self.assertEqual(int(row.group(1).replace(" ", "")), self.constants[constant])

    def test_the_part_size_is_the_one_the_browser_will_send(self):
        # Written as MiB in the document and as bytes in the code, so this is
        # the one row that needs converting rather than comparing.
        row = re.search(r"^\|\s*Multipart part size\s*\|\s*(\d+) MiB\s*\|", self.text, re.M)
        self.assertIsNotNone(row)
        self.assertEqual(int(row.group(1)) * 1024 * 1024, self.constants["defaultPartSizeBytes"])

    def test_every_variable_the_limits_table_names_is_read_by_the_code(self):
        # A table that names a variable nothing reads is how
        # HIDEVIDEO_RECONCILE_VALIDATION_SEC survived: documented, settable in
        # appearance, and connected to nothing.
        source = CONFIG_GO.read_text(encoding="utf-8")
        table = self.text[self.text.index("| Limit | Value | Variable |"):]
        table = table[: table.index("\n\n")]
        names = re.findall(r"`(HIDEVIDEO_[A-Z_]+|ADVERSARIAL_[A-Z_]+)`", table)
        self.assertTrue(names)
        for name in names:
            with self.subTest(variable=name):
                self.assertIn(f'"{name}"', source)


# The counts are written as words, because the document is prose. Only the range
# this repository actually produces is covered; an unmapped number fails loudly
# here rather than silently passing an `assertIn` against a string that is not
# in the document.
_WORDS = {
    1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven",
    8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve",
    13: "thirteen", 14: "fourteen", 15: "fifteen", 16: "sixteen",
    17: "seventeen", 18: "eighteen", 19: "nineteen", 20: "twenty",
    21: "twenty-one", 22: "twenty-two", 23: "twenty-three", 24: "twenty-four",
    25: "twenty-five", 26: "twenty-six", 27: "twenty-seven",
    28: "twenty-eight", 29: "twenty-nine", 30: "thirty",
}


def _words(value: int) -> str:
    if value not in _WORDS:
        raise AssertionError(
            f"{value} is outside the range this test can spell; extend _WORDS "
            "and update the document in the same change"
        )
    return _WORDS[value]


if __name__ == "__main__":
    unittest.main()
