"""The files the first tracker-reference scrub cleaned stay clean (#4055).

This repo is public. The public-safety scan found issue references into other
trackers, `<repo>#N` and `<owner>/<repo>#N`, which can name a private repo.
The first chunk of the scrub (#4061) reworded every such reference in the five
files below. This test keeps one from coming back in those files.

The rule is the shared leak scanner's cross-repo-reference shape, with only
this repo's own references exempt: a bare `#N` and `wow-overseer#N` are this
repo's issues. The pattern names no other repo, so this file carries no
private name. As later chunks clean more files, add them to SCRUBBED.
"""

import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent

SCRUBBED = (
    "dungeonpace.py",
    "dungeonpath.py",
    "dungeonstall.py",
    "docs/OPERATIONS.md",
    "docs/design/guild-rank-motd.md",
    # Chunk 2: the craft family. Every reference in these became a
    # `tracker-<sha256[:8]>` provenance token, so the same private ticket
    # reads as the same token wherever two files discussed it.
    "craft.py",
    "craft_rhythm.py",
    "craft_supply.py",
    "craftpleas.py",
    "raidcraft.py",
    "guildcraft.py",
    "tools/craftbook_from_dbc.py",
    "tests/test_craft.py",
    "tests/test_craft_rhythm.py",
    "tests/test_craft_supply.py",
    "tests/test_craftpleas.py",
    "tests/test_guildcraft.py",
    # Chunk 3, first half: the bridge, the largest file. Same token rule. The
    # rewrite touched spans only and kept every line.
    "bridge.py",
    # Chunk 4: the migration dry-run doc and the four small modules it
    # travels with. Same token rule, so a work item scrubbed in an earlier
    # chunk reads as the same token here.
    "docs/agents/area-migration-dryrun.md",
    "bag_pressure.py",
    "townslot.py",
    "jobs.py",
    "professions.py",
    # Chunk 3, second half: the map server. Same token rule. The rewrite
    # touched spans only and kept every line.
    "map_server.py",
    # Chunk 5: the enroll module and the test that pins it. Same token rule.
    "enroll.py",
    "tests/test_enroll.py",
)

# The scanner's repo_ref_pattern with an allow-list of this repo alone: not
# mid-word or the tail of a path, an optional `owner/`, then a repo name whose
# last character before `#` is alphanumeric (so prose like "Post-#77" is not a
# reference).
TRACKER_REF = re.compile(
    r"(?<![\w/-])"
    r"(?!(?:[a-z0-9][a-z0-9._-]*/)?wow-overseer#)"
    r"(?:[a-z0-9][a-z0-9._-]*/)?"
    r"[a-z][a-z0-9_]*(?:-[a-z0-9]+)*[a-z0-9]#\d+\b",
    re.I,
)


def tracker_refs(text):
    return [m.group(0) for m in TRACKER_REF.finditer(text)]


def ref(repo, number):
    """A `<repo>#N` sample, joined at run time so this file never holds the
    shape the public leak scan flags."""
    return f"{repo}#{number}"


class ThePatternMatchesTheScrubbedShapes(unittest.TestCase):
    def test_a_bare_reference_to_another_repo_is_caught(self):
        self.assertEqual(
            tracker_refs(f"sit in different groups ({ref('some-tracker', 3173)});"),
            [ref("some-tracker", 3173)],
        )

    def test_an_owner_qualified_reference_is_caught_whole(self):
        self.assertEqual(
            tracker_refs(f"(owning ticket `{ref('an-owner/other-repo', 1573)}`)."),
            [ref("an-owner/other-repo", 1573)],
        )

    def test_a_reference_in_a_docstring_first_line_is_caught(self):
        self.assertEqual(
            tracker_refs(
                f'"""Step down a dungeon, and back up ({ref("other-repo", 767)}).'
            ),
            [ref("other-repo", 767)],
        )

    def test_this_repos_own_references_pass(self):
        for text in (
            "see #3669",
            ref("wow-overseer", 4018),
            ref("an-owner/wow-overseer", 4018),
        ):
            with self.subTest(text=text):
                self.assertEqual(tracker_refs(text), [])

    def test_a_hyphenated_word_before_a_local_issue_passes(self):
        self.assertEqual(tracker_refs("Post-#77 work"), [])


class TheScrubbedFilesCarryNoTrackerReference(unittest.TestCase):
    def test_each_scrubbed_file_is_clean(self):
        for rel in SCRUBBED:
            with self.subTest(file=rel):
                text = (ROOT / rel).read_text(encoding="utf-8")
                self.assertEqual(tracker_refs(text), [], rel)


if __name__ == "__main__":
    unittest.main()
