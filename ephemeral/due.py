"""`eph due`: open `awaiting-live-check` issues that have a runnable proof.

An issue body names its decree with one line, `Proof: decree <id>`. A ticket is
due when that decree is on the default branch, proves that issue, and no batch
under `<results_dir>/<decree>/` holds its slot: a decided batch of an older
version of the decree does not, and neither do fewer than MAX_UNCLEAR_BATCHES
batches of the current version decided `unclear`. Read-only: it lists, it
never writes to GitHub or the cluster.
"""

import base64
import hashlib
import json
import pathlib
import re
import tempfile

from .miniyaml import YamlError, loads

LABEL_WAITING = "awaiting-live-check"
DEFAULT_TICKET_REPOS = ("quadseven/wow-overseer", "quadseven/mod-overseer")
# Batches decided `unclear` before a decree stops coming due (see has_submission).
MAX_UNCLEAR_BATCHES = 3
PROOF_RE = re.compile(
    r"^[ \t]*Proof:[ \t]+decree[ \t]+([a-z0-9][a-z0-9-]*)[ \t]*$", re.M
)


def proof_decree(body):
    """The decree id named by the first Proof line of an issue body, or ''."""
    m = PROOF_RE.search(body or "")
    return m.group(1) if m else ""


def proves_issue(decree, repo, n, default_repo=None):
    """True when the decree's `proves` names issue n of repo."""
    proves = (decree or {}).get("proves")
    if isinstance(proves, int) and not isinstance(proves, bool):
        return (default_repo is None or repo == default_repo) and proves == n
    if not isinstance(proves, list):
        return False
    for p in proves:
        if isinstance(p, dict) and p.get("issue") == n and p.get("repo", repo) == repo:
            return True
    return False


def _older_version(batch, decree_sha):
    """True when the batch record names a decree hash other than the current one.

    A record with no readable hash is not older: nothing shows which version
    ran, so it counts as the current one.
    """
    if decree_sha is None:
        return False
    try:
        recorded = json.loads(batch.read_text(encoding="utf-8")).get("decree_sha256")
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(recorded, str) and bool(recorded) and recorded != decree_sha


def has_submission(results_dir, decree_id, decree_sha=None):
    """True while a batch still holds the decree's slot.

    A batch decided `unclear` (an INVALID run, or fix presence unverified)
    posts nothing, so the decree comes due again until it has
    MAX_UNCLEAR_BATCHES unclear batches. A decided batch of an older version
    of the decree (its record's `decree_sha256` is not `decree_sha`, the hash
    of the text now on the default branch) holds nothing either: the rewritten
    decree has never run, so it comes due under the same id instead of needing
    a rename. Any pending or unreadable batch, and any other decided batch of
    the current version, keeps it submitted.
    """
    d = pathlib.Path(results_dir) / decree_id
    if not (d.is_dir() and any(d.iterdir())):
        return False
    batches = sorted(d.glob("batch-*.json"))
    if not batches:
        return True
    unclear = 0
    for b in batches:
        decision = d / f"decision-{b.stem[len('batch-') :]}.json"
        try:
            outcome = json.loads(decision.read_text(encoding="utf-8"))["outcome"]
        except (OSError, ValueError, KeyError, TypeError):
            return True
        if _older_version(b, decree_sha):
            continue
        if outcome != "unclear":
            return True
        unclear += 1
    return unclear >= MAX_UNCLEAR_BATCHES


def decree_hash(text):
    """The `decree_sha256` submit records for this decree text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def fetch_decree_text(gh, repo, decree_id):
    """The decree's text on the default branch, or None when absent or unreadable."""
    doc = gh.api(
        f"repos/{repo}/contents/data/decrees/{decree_id}.yaml?ref=main", missing_ok=True
    )
    if not doc or doc.get("encoding") != "base64":
        return None
    try:
        return base64.b64decode(doc["content"]).decode("utf-8")
    except ValueError:
        return None


def load_decree(gh, repo, decree_id):
    """The decree parsed from the default branch, or None when absent or unreadable."""
    text = fetch_decree_text(gh, repo, decree_id)
    if text is None:
        return None
    try:
        return loads(text)
    except YamlError:
        return None


def due(gh, cfg, repos=None):
    """[(repo, issue number, decree id)] oldest issue first."""
    out = []
    if repos is None:
        repos = (
            DEFAULT_TICKET_REPOS
            if cfg.decree_repo == DEFAULT_TICKET_REPOS[0]
            else (cfg.decree_repo,)
        )
    for repo in repos:
        issues = (
            gh.api(
                f"repos/{repo}/issues?state=open&labels={LABEL_WAITING}"
                "&sort=created&direction=asc&per_page=100",
                paginate=True,
            )
            or []
        )
        for it in issues:
            if "pull_request" in it:
                continue
            did = proof_decree(it.get("body"))
            if not did:
                continue
            text = fetch_decree_text(gh, cfg.decree_repo, did)
            if text is None or has_submission(cfg.results_dir, did, decree_hash(text)):
                continue
            try:
                decree = loads(text)
            except YamlError:
                continue
            if proves_issue(decree, repo, it["number"], default_repo=cfg.decree_repo):
                out.append((it.get("created_at", ""), repo, it["number"], did))
    out.sort()
    return [(repo, number, did) for _, repo, number, did in out]


def submit_due(cfg, gh, count, opts, submit_fn, errors, out=print):
    """Submit the first `count` due decrees, oldest issue first.

    Each decree is read from the default branch and tried as a dry run first;
    one whose dry run (or submit) raises one of `errors` is skipped with the
    reason printed, and the next due decree takes its slot. `opts` carries the
    submit options (`control` is forced to auto). Returns (submitted, skipped)
    as lists of (repo, issue, decree id) and (repo, issue, decree id, reason).
    """
    submitted, skipped = [], []
    if count < 1:
        return submitted, skipped
    args = dict(opts, control="auto")
    dry = bool(args.get("dry_run"))
    for repo, n, did in due(gh, cfg):
        if len(submitted) >= count:
            break
        text = fetch_decree_text(gh, cfg.decree_repo, did)
        if text is None:
            skipped.append((repo, n, did, "decree unreadable on the default branch"))
            out(f"skipped {repo}#{n} {did}: {skipped[-1][3]}")
            continue
        try:
            with tempfile.TemporaryDirectory() as tmp:
                path = pathlib.Path(tmp) / f"{did}.yaml"
                path.write_text(text, encoding="utf-8")
                submit_fn(path, dict(args, dry_run=True))
                # The dry run took time; a racing submit may have landed meanwhile.
                if has_submission(cfg.results_dir, did, decree_hash(text)):
                    raise ValueError("a submission appeared since the dry run")
                if not dry:
                    submit_fn(path, dict(args, dry_run=False))
        except (*errors, ValueError) as exc:
            skipped.append((repo, n, did, str(exc)))
            out(f"skipped {repo}#{n} {did}: {exc}")
            continue
        submitted.append((repo, n, did))
        out(f"{'checked' if dry else 'submitted'} {repo}#{n} {did}")
    return submitted, skipped
