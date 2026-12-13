"""Guard: `awaiting-live-check` goes on only with a proof an agent can run.

A ticket labelled `awaiting-live-check` with no `Proof:` line waits forever:
`eph due` skips it, and on 2026-12-07 224 of 247 waiting tickets had none.
This guard runs when the label is added. It keeps the label when the body
names one of:

- `Proof: decree <id>`: a decree on wow-overseer main whose `proves` names
  this ticket, or a decree file of that id on the head of an open
  wow-overseer pull request (one still in review);
- `Proof: read <what>`: a read-only check (a wowsql query, a log read) for a
  criterion a proving world cannot show, which the live-check reader runs.

Otherwise it takes the label off and leaves one marker comment saying what to
add, edited in place on a repeat.
"""

import json
import os
import re
import sys

from .due import LABEL_WAITING, load_decree, proof_decree, proves_issue

DECREE_REPO = "quadseven/wow-overseer"
MARKER = "<!-- live-check-proof-guard -->"
READ_RE = re.compile(r"^[ \t]*Proof:[ \t]+read[ \t]+(\S.{9,})$", re.M)
MAX_OPEN_PULLS = 100


def read_proof(body):
    """The text of the first `Proof: read <what>` line (10 characters or more), or ''."""
    m = READ_RE.search(body or "")
    return m.group(1).strip() if m else ""


def decree_in_open_pull(gh, decree_id):
    """True when an open wow-overseer pull request's head carries the decree file."""
    pulls = (
        gh.api(f"repos/{DECREE_REPO}/pulls?state=open&per_page={MAX_OPEN_PULLS}") or []
    )
    for p in pulls:
        sha = ((p.get("head") or {}).get("sha")) or ""
        if not sha:
            continue
        doc = gh.api(
            f"repos/{DECREE_REPO}/contents/data/decrees/{decree_id}.yaml?ref={sha}",
            missing_ok=True,
        )
        if doc:
            return True
    return False


def verdict(gh, repo, number, body):
    """(ok, why): whether the body names a runnable proof for issue `number` of `repo`."""
    did = proof_decree(body)
    if did:
        d = load_decree(gh, DECREE_REPO, did)
        if d is not None:
            if proves_issue(d, repo, number, default_repo=DECREE_REPO):
                return True, f"decree {did} on main proves it"
            return False, (
                f"decree `{did}` is on wow-overseer main but its `proves` does not name "
                f"{repo}#{number}"
            )
        if decree_in_open_pull(gh, did):
            return True, f"decree {did} is in an open pull request"
        return (
            False,
            f"decree `{did}` is neither on wow-overseer main nor in an open pull request",
        )
    if read_proof(body):
        return True, "a read-only proof is named"
    return False, "the body has no `Proof:` line"


def message(why):
    return (
        f"{MARKER}\n"
        f"`{LABEL_WAITING}` came off: {why}. A ticket waits on a live check only with a proof an "
        "agent can run. Add one line to the body, then add the label again:\n\n"
        "- `Proof: decree <id>` for a decree in wow-overseer `data/decrees/` (docs/EPHEMERAL.md), "
        "on main or in an open pull request, whose `proves` names this ticket;\n"
        "- `Proof: read <the read-only check>` when a proving world cannot show the criterion "
        "(a read-only realm query or a log read)."
    )


def run(gh, event, repo, out=print):
    """Act on one `issues` event. Returns 'kept', 'removed' or 'ignored'."""
    if event.get("action") != "labeled":
        return "ignored"
    if ((event.get("label") or {}).get("name")) != LABEL_WAITING:
        return "ignored"
    issue = event.get("issue") or {}
    if "pull_request" in issue or issue.get("state") != "open":
        return "ignored"
    n = issue["number"]
    # The event's body can be stale when the label and an edit land together.
    body = (gh.api(f"repos/{repo}/issues/{n}") or {}).get("body") or ""
    ok, why = verdict(gh, repo, n, body)
    if ok:
        out(f"{repo}#{n}: kept, {why}")
        return "kept"
    gh.api(f"repos/{repo}/issues/{n}/labels/{LABEL_WAITING}", "DELETE", missing_ok=True)
    text = message(why)
    comments = (
        gh.api(f"repos/{repo}/issues/{n}/comments?per_page=100", paginate=True) or []
    )
    mine = [c for c in comments if MARKER in (c.get("body") or "")]
    if mine:
        gh.api(
            f"repos/{repo}/issues/comments/{mine[-1]['id']}", "PATCH", {"body": text}
        )
    else:
        gh.api(f"repos/{repo}/issues/{n}/comments", "POST", {"body": text})
    out(f"{repo}#{n}: removed, {why}")
    return "removed"


def main(argv=None):
    from . import ghx

    with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as f:
        event = json.load(f)
    repo = os.environ["GITHUB_REPOSITORY"]
    try:
        run(ghx.Gh(env=os.environ), event, repo)
    except ghx.GhError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
