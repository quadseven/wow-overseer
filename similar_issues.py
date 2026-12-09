"""Find an open issue that already says what a filer is about to file.

The quest and corpse ticket filers (questtickets.py, corpstickets.py) open one
issue per subject they track. A person, another agent or an earlier filer can
open the same subject's issue by hand, and the filer's own ledger does not know
it, so the subject gets a second issue. Before filing, the filer asks this
module whether an open issue already covers it.

TWO TIERS, NO MODEL.

  * The signature. A filed title names its subject ("Quest 843 is broken: ...",
    "Quest 566 stalled: ..."). Two titles with the same signature are the same
    subject, whatever else they say; two with different signatures are never
    the same subject, however alike their words (two class quests share a
    title and differ in id).
  * The words. When either title has no signature, the share of title words
    the two have in common (Jaccard over normalized words, the filer's own
    template words left out) decides, at MATCH_SCORE or above. The same score
    ranks the issues listed as related when nothing matches.

PURE: issues in, a verdict out. The scan of open issues is the caller's, and a
caller that cannot read them files as before (fail closed toward a new issue,
never toward silence).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Two titles without a shared signature match from this share of words up.
MATCH_SCORE = 0.8
# A related link needs at least this share of words in common.
RELATED_SCORE = 0.25
# At most this many related issues are named on a new issue.
MAX_RELATED = 3
# At most this many open issues are scanned for one filing.
MAX_SCAN = 500

# "Quest 843", "quest #843": the subject a quest ticket names.
SIGNATURE = re.compile(r"\bquest\s+#?(\d{1,6})\b", re.IGNORECASE)
WORD = re.compile(r"[a-z0-9']+")
# The filers' template words, and words too common to tell two titles apart.
STOP_WORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "at",
        "broken",
        "for",
        "in",
        "is",
        "it",
        "of",
        "on",
        "quest",
        "stalled",
        "the",
        "to",
        "with",
    }
)


@dataclass(frozen=True)
class Verdict:
    """`match` is the open issue's number the subject already has, or None.
    `related` are up to MAX_RELATED other open issues worth naming, best
    first, as (number, title)."""

    match: int | None
    related: tuple = ()


def signature(title: str) -> str:
    """'quest:843' for a title that names quest 843, '' when it names none."""
    found = SIGNATURE.search(title or "")
    return "quest:%d" % int(found.group(1)) if found else ""


def words(title: str) -> frozenset:
    """The title's distinguishing words: lowercased, numbers and template
    words left out."""
    return frozenset(
        w.strip("'")
        for w in WORD.findall((title or "").lower())
        if w.strip("'") and w.strip("'") not in STOP_WORDS and not w.isdigit()
    )


def word_score(a: str, b: str) -> float:
    """The share of distinguishing words two titles have in common (Jaccard)."""
    left, right = words(a), words(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def find(title: str, issues) -> Verdict:
    """The open issue among `issues` (GitHub issue dicts) that already covers
    `title`, and the related ones. Pull requests and malformed rows are
    skipped; at most MAX_SCAN issues are read."""
    own = signature(title)
    scored = []
    for issue in list(issues or ())[:MAX_SCAN]:
        if not isinstance(issue, dict) or issue.get("pull_request"):
            continue
        number, other = issue.get("number"), issue.get("title")
        if not isinstance(number, int) or not isinstance(other, str):
            continue
        theirs = signature(other)
        if own and theirs:
            if own == theirs:
                return Verdict(number)
            scored.append((word_score(title, other), number, other))
            continue
        score = word_score(title, other)
        if score >= MATCH_SCORE:
            return Verdict(number)
        scored.append((score, number, other))
    scored.sort(key=lambda s: (-s[0], s[1]))
    related = tuple(
        (number, other) for score, number, other in scored if score >= RELATED_SCORE
    )[:MAX_RELATED]
    return Verdict(None, related)


def related_section(related) -> str:
    """The lines a new issue carries for its related open issues, '' for none."""
    if not related:
        return ""
    lines = ["", "## Related open issues", ""]
    lines += ["- #%d %s" % (number, title) for number, title in related]
    return "\n".join(lines) + "\n"
