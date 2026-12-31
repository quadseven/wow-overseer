"""`eph due`: open `awaiting-live-check` issues that have a runnable proof.

An issue body names its decree with one line, `Proof: decree <id>`. A ticket is
due when that decree is on the default branch, proves that issue, and no batch
under `<results_dir>/<decree>/` holds its slot: a decided batch of an older
version of the decree does not, and neither do fewer than MAX_UNCLEAR_BATCHES
batches of the current version decided `unclear`. Read-only: it lists, it
never writes to GitHub or the cluster.
"""

import base64
import pathlib
import re
import tempfile
from datetime import datetime, timezone
from urllib.parse import quote

from . import anchors as anchors_mod, batchstore, candidate
from .miniyaml import YamlError, loads

LABEL_WAITING = "awaiting-live-check"
DEFAULT_TICKET_REPOS = ("quadseven/wow-overseer", "quadseven/mod-overseer")
# Batches decided `unclear` before a decree stops coming due (see has_active_submission).
MAX_UNCLEAR_BATCHES = batchstore.MAX_UNCLEAR_BATCHES
PROOF_RE = re.compile(
    r"^[ \t]*Proof:[ \t]+decree[ \t]+([a-z0-9][a-z0-9-]*)[ \t]*$", re.MULTILINE
)


def proof_decree(body):
    """The decree id named by the first Proof line of an issue body, or ''."""
    m = PROOF_RE.search(body or "")
    return m.group(1) if m else ""


def proves_issue(decree, repo, n, default_repo=None):
    """True when the decree's `proves` names issue n of repo."""
    targets = batchstore.normalize_proves(
        (decree or {}).get("proves"), default_repo or repo
    )
    return any(p.get("issue") == n and p.get("repo", repo) == repo for p in targets)


def fetch_decree_text(gh, repo, decree_id):
    """The decree's text on the default branch, or None when absent or unreadable."""
    return _fetch_text(gh, repo, f"{decree_id}.yaml")


def _fetch_text(gh, repo, name):
    doc = gh.api(f"repos/{repo}/contents/data/decrees/{name}?ref=main", missing_ok=True)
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


def _due_label(cfg):
    return str(getattr(cfg, "due_label", "") or "").strip()


def _issue_labels(issue):
    names = set()
    for item in (issue or {}).get("labels") or ():
        name = item.get("name") if isinstance(item, dict) else item
        if name:
            names.add(str(name))
    return names


def due(gh, cfg, repos=None):
    """[(repo, issue number, decree id)]: a trial of a candidate build, then oldest issue first.

    A candidate is tried because a roll is near; behind the older tickets its turn
    would come when the realm already runs that build and submit refuses it.
    """
    out = []
    if repos is None:
        repos = (
            DEFAULT_TICKET_REPOS
            if cfg.decree_repo == DEFAULT_TICKET_REPOS[0]
            else (cfg.decree_repo,)
        )
    second = _due_label(cfg)
    wanted_labels = [LABEL_WAITING] + ([second] if second else [])
    label_query = quote(",".join(wanted_labels), safe=",")
    for repo in repos:
        issues = (
            gh.api(
                f"repos/{repo}/issues?state=open&labels={label_query}"
                "&sort=created&direction=asc&per_page=100",
                paginate=True,
            )
            or []
        )
        for it in issues:
            if "pull_request" in it:
                continue
            if second and not set(wanted_labels) <= _issue_labels(it):
                continue
            did = proof_decree(it.get("body"))
            if not did:
                continue
            text = fetch_decree_text(gh, cfg.decree_repo, did)
            if text is None or batchstore.has_active_submission(
                cfg.results_dir, did, batchstore.decree_hash(text)
            ):
                continue
            try:
                decree = loads(text)
            except YamlError:
                continue
            if proves_issue(decree, repo, it["number"], default_repo=cfg.decree_repo):
                world = decree.get("world")
                later = not (isinstance(world, dict) and candidate.named(world))
                out.append((later, it.get("created_at", ""), repo, it["number"], did))
    out.sort()
    return [(repo, number, did) for _, _, repo, number, did in out]


def _undecided_batch(results_dir):
    """(decree id, batch id) of the first batch record with no decision, or None."""
    for did, batch, _record in batchstore.iter_batches(results_dir):
        try:
            batchstore.load_decision(results_dir, did, batch)["outcome"]
        except (OSError, ValueError, KeyError, TypeError):
            return did, batch
    return None


def _utc_now(clock):
    value = clock() if clock is not None else datetime.now(timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _in_quiet_hours(cfg, clock):
    start, end = getattr(cfg, "due_quiet_hours", (0, 0))
    start, end = int(start), int(end)
    if start == end:
        return False
    hour = _utc_now(clock).hour
    return (start <= hour < end) if start < end else (hour >= start or hour < end)


def submit_due(cfg, gh, count, opts, submit_fn, errors, out=print, clock=None):
    """Submit the first `count` due decrees, oldest issue first.

    Each decree is read from the default branch and tried as a dry run first;
    one whose dry run (or submit) raises one of `errors` is skipped with the
    reason printed, and the next due decree takes its slot. `opts` carries the
    submit options (`control` is forced to auto). Returns (submitted, skipped)
    as lists of (repo, issue, decree id) and (repo, issue, decree id, reason).

    Three runner settings can hold the loop back, and all are off unless set:
    `due_quiet_hours` (UTC start, end) sends nothing inside the window;
    `due_one_at_a_time` stops when any earlier batch record has no decision
    yet; and `due_label` requires the issue to carry that label as well as
    awaiting-live-check, read again directly before each real submission.
    """
    submitted, skipped = [], []
    if count < 1:
        return submitted, skipped
    quiet = getattr(cfg, "due_quiet_hours", (0, 0))
    if _in_quiet_hours(cfg, clock):
        out(
            "due: quiet hours %02d:00-%02d:00Z, nothing sent"
            % (int(quiet[0]), int(quiet[1]))
        )
        return submitted, skipped
    one_at_a_time = bool(getattr(cfg, "due_one_at_a_time", False))
    second = _due_label(cfg)
    if one_at_a_time:
        pending = _undecided_batch(cfg.results_dir)
        if pending:
            out(
                "due: batch %s of %s is undecided, nothing sent"
                % (pending[1], pending[0])
            )
            return submitted, skipped
    try:
        due_list = due(gh, cfg)
    except (*errors, ValueError) as exc:
        out(f"due: GitHub could not be read, nothing sent: {exc}")
        return submitted, skipped
    if second and not due_list:
        out(f"due: no due ticket carries the {second} label, nothing sent")
        return submitted, skipped
    try:
        anchors_text = _fetch_text(gh, cfg.decree_repo, anchors_mod.FILE_NAME)
    except (*errors, ValueError) as exc:
        out(f"due: GitHub could not be read, nothing sent: {exc}")
        return submitted, skipped
    if anchors_text is None:
        out("due: anchors.yaml is unreadable on the default branch, using this tree's")
    args = dict(opts, control="auto")
    dry = bool(args.get("dry_run"))
    for repo, n, did in due_list:
        if len(submitted) >= count:
            break
        if one_at_a_time:
            pending = _undecided_batch(cfg.results_dir)
            if pending:
                out(
                    "due: batch %s of %s is undecided, waiting"
                    % (pending[1], pending[0])
                )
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
                if anchors_text is not None:
                    path.with_name(anchors_mod.FILE_NAME).write_text(
                        anchors_text, encoding="utf-8"
                    )
                submit_fn(path, dict(args, dry_run=True))
                # The dry run took time; a racing submit may have landed meanwhile.
                if batchstore.has_active_submission(
                    cfg.results_dir, did, batchstore.decree_hash(text)
                ):
                    raise ValueError("a submission appeared since the dry run")
                if second and not dry:
                    try:
                        fresh = gh.api(f"repos/{repo}/issues/{n}")
                    except (*errors, ValueError) as exc:
                        out(f"due: GitHub could not be read, nothing sent: {exc}")
                        return submitted, skipped
                    if fresh is None or not {LABEL_WAITING, second} <= _issue_labels(
                        fresh
                    ):
                        skipped.append(
                            (
                                repo,
                                n,
                                did,
                                f"the {second} label is no longer on the ticket",
                            )
                        )
                        out(f"skipped {repo}#{n} {did}: {skipped[-1][3]}")
                        continue
                if not dry:
                    submit_fn(path, dict(args, dry_run=False))
        except (*errors, ValueError) as exc:
            skipped.append((repo, n, did, str(exc)))
            out(f"skipped {repo}#{n} {did}: {exc}")
            continue
        submitted.append((repo, n, did))
        out(f"{'checked' if dry else 'submitted'} {repo}#{n} {did}")
    return submitted, skipped
