"""check.yml and build.yml trigger on every file their jobs depend on (#1845).

Both workflows are scoped by path. A pull request that touches only files
outside that scope runs no tests and builds no image, so the next pull
request that does match goes red for a change it did not make. Two gaps of
that kind existed: check.yml skipped app/, index.html, docs/, README.md and
other files that test modules read as text, and build.yml skipped app/,
which the Dockerfile copies into the image.

These tests read both workflows as text (the suite is stdlib only, so no YAML
parser) and match real tracked files against the filters with GitHub's glob
rules: `**` crosses directories, `*` does not.

check.yml runs on every pull request so that its `check verdict` job can be
a required check. Its pull request scope is the `changes` job's SUITE_PATHS,
one regex per push-filter glob in the same order. `CheckClassifierTest` holds
the two to one list, glob for glob, and checks the regex against every
tracked file.

They also hold the two check.python.yml callers in check.yml to one pinned
SHA, so a bump cannot reach one job and miss the other.
"""

import pathlib
import re
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKFLOWS = ROOT / ".github" / "workflows"
CHECK_YML = WORKFLOWS / "check.yml"
BUILD_YML = WORKFLOWS / "build.yml"
DOCKERFILE = ROOT / "Dockerfile"
DOCKERIGNORE = ROOT / ".dockerignore"


def _trigger_paths(text, event):
    """The `paths:` list under `on: <event>:` in a workflow file."""
    lines = text.splitlines()
    out = []
    in_event = in_paths = False
    for line in lines:
        if re.match(rf"^  {event}:\s*$", line):
            in_event, in_paths = True, False
            continue
        if in_event and re.match(r"^  \S", line):
            break
        if in_event and re.match(r"^    paths:\s*$", line):
            in_paths = True
            continue
        if in_paths:
            m = re.match(r"^      - '([^']+)'\s*$", line)
            if m:
                out.append(m.group(1))
            elif line.strip():
                in_paths = False
    if not out:
        raise AssertionError(f"no paths list under on.{event}")
    return out


def _glob_regex(pattern):
    """GitHub path-filter glob to a regex: `**` crosses `/`, `*` and `?` do not."""
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def _matches(path, patterns):
    return any(_glob_regex(p).match(path) for p in patterns)


def _glob_ere(pattern):
    """A push-filter glob as the ERE check.yml's `changes` job spells it."""
    if not re.fullmatch(r"[A-Za-z0-9_./*-]+", pattern):
        raise AssertionError(f"{pattern!r}: no ERE rule for this glob syntax")
    out = []
    i = 0
    while i < len(pattern):
        if pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == ".":
            out.append(r"\.")
            i += 1
        else:
            out.append(pattern[i])
            i += 1
    return "".join(out)


def _suite_paths(text):
    """The single-quoted entries of the `SUITE_PATHS=( ... )` array in check.yml."""
    m = re.search(r"^\s+SUITE_PATHS=\(\n(.*?)^\s+\)\s*$", text, re.M | re.S)
    if not m:
        raise AssertionError("check.yml has no SUITE_PATHS array")
    out = []
    for line in m.group(1).splitlines():
        entry = re.fullmatch(r"\s+'([^']+)'\s*", line)
        if not entry:
            raise AssertionError(f"unexpected SUITE_PATHS line: {line!r}")
        out.append(entry.group(1))
    return out


def _suite_regex(text):
    """SUITE_RE as the job builds it: the entries joined by `|`, anchored at
    both ends. Use it with fullmatch, which is what `^(...)$` means to grep."""
    if 'SUITE_RE="^($(IFS=\'|\'; echo "${SUITE_PATHS[*]}"))\\$"' not in text:
        raise AssertionError("check.yml no longer builds SUITE_RE the expected way")
    return re.compile("(" + "|".join(_suite_paths(text)) + ")")


def _tracked(*pathspecs):
    out = subprocess.run(
        ["git", "ls-files", "--", *pathspecs],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [p for p in out.splitlines() if p]


def _dockerfile_copy_sources():
    """Every source path named by a COPY in the Dockerfile (without --from)."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    joined = re.sub(r"\\\n", " ", text)
    sources = []
    for line in joined.splitlines():
        parts = line.split()
        if not parts or parts[0] != "COPY":
            continue
        if any(a.startswith("--from") for a in parts[1:]):
            continue
        args = [a for a in parts[1:] if not a.startswith("--")]
        sources.extend(args[:-1])
    return sources


class GlobTest(unittest.TestCase):
    def test_glob_rules(self):
        self.assertTrue(_matches("a/b/c.py", ["**.py"]))
        self.assertTrue(_matches("app/ui.js", ["app/**"]))
        self.assertTrue(_matches("index.html", ["*.html"]))
        self.assertFalse(_matches("app/ui.js", ["*.js"]))
        self.assertFalse(_matches("mod-overseer/x.cpp", ["mod-overseer"]))


class CheckPathsTest(unittest.TestCase):
    # Files the tests read as text. Each must trigger check.yml, or a change
    # to it alone runs none of the tests that read it.
    READ_AS_TEXT = (
        "app/ui.js",
        "app/api.js",
        "index.html",
        "README.md",
        "docs/HISTORY.md",
        "AGENTS.md",
        "Dockerfile",
        "manifest.webmanifest",
        "scripts/check-locally.sh",
        ".loom/validation.conf",
        ".github/workflows/build.yml",
        "tests/fixtures/strategy_names.txt",
        "data/bis/NOTICE.txt",
    )

    def setUp(self):
        self.text = CHECK_YML.read_text(encoding="utf-8")

    def _assert_covered(self, paths):
        patterns = _trigger_paths(self.text, "push")
        missed = [p for p in paths if not _matches(p, patterns)]
        self.assertEqual(missed, [], "check.yml on.push skips these")
        suite_re = _suite_regex(self.text)
        missed = [p for p in paths if not suite_re.fullmatch(p)]
        self.assertEqual(missed, [], "check.yml's changes job skips these on a PR")

    def test_files_the_tests_read_trigger_check(self):
        for path in self.READ_AS_TEXT:
            self.assertTrue((ROOT / path).exists(), f"{path} is gone; update this list")
        self._assert_covered(self.READ_AS_TEXT)

    def test_ephemeral_decrees_trigger_check(self):
        # The decree lint tests read these as data; a decree-only change must run them.
        tracked = _tracked("data/decrees")
        self.assertIn("data/decrees/anchors.yaml", tracked)
        self._assert_covered(tracked)

    def test_forge_files_trigger_check(self):
        # The forge tests read the class map and the example config as data, so a
        # change to either alone must run them.
        tracked = _tracked("forge", "data/forge")
        self.assertIn("data/forge/table-classes.yaml", tracked)
        self.assertIn("data/forge/config.example.env", tracked)
        self._assert_covered(tracked)

    def test_ephemeral_config_example_triggers_check(self):
        # The drift test reads it; a config-only change must run that test.
        example = ["data/ephemeral/config.example.env"]
        self.assertEqual(_tracked(*example), example)
        self._assert_covered(example)

    def test_every_app_and_docs_file_triggers_check(self):
        tracked = _tracked("app", "docs", "*.html", "*.css", "*.js")
        self.assertTrue(tracked, "git ls-files found nothing to check")
        self._assert_covered(tracked)

    def test_one_pinned_sha_for_check_python(self):
        shas = re.findall(
            r"uses: quadseven/infra-public/\.github/workflows/check\.python\.yml@(\S+)",
            self.text,
        )
        self.assertEqual(len(shas), 2, "expected the unittest and lint callers")
        self.assertEqual(len(set(shas)), 1, f"check.python.yml pinned at {shas}")
        self.assertRegex(shas[0], r"^[0-9a-f]{40}$")

    def test_requirements_comment_names_every_pin(self):
        reqs = (ROOT / "tests" / "requirements.txt").read_text(encoding="utf-8")
        names = [
            re.split(r"[=<>~!\[ ]", line, maxsplit=1)[0]
            for line in reqs.splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        self.assertTrue(names)
        for name in names:
            self.assertIn(
                name.lower(), self.text.lower(), f"{name} unnamed in check.yml"
            )


class CheckClassifierTest(unittest.TestCase):
    """The `changes` job's SUITE_PATHS stands in for a pull_request filter."""

    def setUp(self):
        self.text = CHECK_YML.read_text(encoding="utf-8")
        self.push = _trigger_paths(self.text, "push")
        self.suite_re = _suite_regex(self.text)

    def test_pull_request_has_no_path_filter(self):
        # A required check whose workflow never starts sits at "expected".
        block = re.search(r"^  pull_request:(.*?)^  \S", self.text, re.M | re.S)
        self.assertIsNotNone(block, "check.yml no longer runs on pull_request")
        self.assertNotIn("paths", block.group(1))

    def test_suite_paths_are_the_push_filter_glob_for_glob(self):
        self.assertEqual(_suite_paths(self.text), [_glob_ere(p) for p in self.push])

    def test_classifier_agrees_with_the_push_filter_on_every_tracked_path(self):
        # git ls-files lists the submodule as the single path `mod-overseer`,
        # the same name `git diff --name-only` gives a pin bump.
        tracked = _tracked()
        self.assertIn("mod-overseer", tracked)
        differ = [
            p
            for p in tracked
            if bool(self.suite_re.fullmatch(p)) != _matches(p, self.push)
        ]
        self.assertEqual(differ, [])

    def test_glob_semantics(self):
        cases = {
            "x.py": True,
            "a/b/c.py": True,
            "wow-addons/PartyStatus/data.json": True,
            "index.html": True,
            "app/index.html": True,
            "tools/page.html": False,
            "tools/site.js": False,
            "mod-overseer": True,
            "mod-overseer/src/mod_overseer.cpp": False,
            "README.md": True,
            "docs/README.md": True,
            "liveproof/README.md": True,
            "liveproof/probes/wow-overseer/2125.sql": True,
            ".loom/validation.conf": True,
            ".github/workflows/check.yml": True,
            ".github/workflows/check.leak-scan.yml": False,
            "UPSTREAM-PINSxenv": False,
            "Dockerfile.dev": False,
        }
        for path, expected in cases.items():
            with self.subTest(path=path):
                self.assertEqual(bool(self.suite_re.fullmatch(path)), expected)
                self.assertEqual(_matches(path, self.push), expected)

    def test_glob_ere_rejects_syntax_it_cannot_translate(self):
        for pattern in ("data/[ab]/**", "!docs/**", "a?b", "x+y"):
            with self.subTest(pattern=pattern):
                with self.assertRaises(AssertionError):
                    _glob_ere(pattern)


def _dockerignore_rules():
    """Ordered (negated, pattern) rules from .dockerignore."""
    if not DOCKERIGNORE.exists():
        return []
    rules = []
    for raw in DOCKERIGNORE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        pat = line[1:] if negated else line
        if pat.endswith("/"):
            pat = pat.rstrip("/") + "/**"
        rules.append((negated, pat))
    return rules


def _dockerignored(path, rules):
    """Whether .dockerignore excludes `path` from the Docker build context."""
    ignored = False
    for negated, pat in rules:
        pats = [pat, pat[3:]] if pat.startswith("**/") else [pat]
        if _matches(path, pats):
            ignored = not negated
    return ignored


class BuildPathsTest(unittest.TestCase):
    def setUp(self):
        self.text = BUILD_YML.read_text(encoding="utf-8")

    def test_every_dockerfile_copy_source_triggers_build(self):
        sources = _dockerfile_copy_sources()
        self.assertIn("app", sources)
        ignore_rules = _dockerignore_rules()
        files = []
        for src in sources:
            found = [f for f in _tracked(src) if not _dockerignored(f, ignore_rules)]
            self.assertTrue(found, f"Dockerfile copies {src}, which git does not track")
            files.extend(found)
        for event in ("push", "pull_request"):
            patterns = _trigger_paths(self.text, event)
            missed = sorted({f for f in files if not _matches(f, patterns)})
            self.assertEqual(missed, [], f"build.yml on.{event} skips these")

    def test_dockerignore_excludes_agents_docs_and_keeps_runtime_files(self):
        rules = _dockerignore_rules()
        self.assertTrue(_dockerignored("apiv2/AGENTS.md", rules))
        self.assertTrue(_dockerignored("AGENTS.md", rules))
        self.assertFalse(_dockerignored("apiv2/__init__.py", rules))
        self.assertFalse(_dockerignored("tools/metric_watcher.py", rules))
        self.assertTrue(_dockerignored("tools/other.py", rules))

    def test_push_and_pull_request_filters_agree(self):
        self.assertEqual(
            _trigger_paths(self.text, "push"),
            _trigger_paths(self.text, "pull_request"),
        )

    def test_token_comment_names_the_real_variable(self):
        stale = re.search(r"\bDISCORD_TOKEN\b", self.text)
        self.assertIsNone(stale, "build.yml still names DISCORD_TOKEN")
        self.assertIn("DISCORD_BOT_TOKEN", self.text)


if __name__ == "__main__":
    unittest.main()
