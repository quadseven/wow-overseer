"""`eph collect`: copy results off the cluster, decide, post, and close only under the rule.

Order of work for each submitted batch with no finished decision:

1. copy every `eph-result-*` ConfigMap to `<results_dir>/<decree>/<run>.json`;
2. decide with `decide.decide` (control and treatment, validity, fix presence);
3. post, never from a pod: the issue comment is idempotent (hidden marker),
   boxes are ticked BEFORE a close, an epic is never closed, and a close needs
   all of: outcome `proven`, the decree on the default branch byte for byte,
   an approval of that decree's pull request by someone other than its author
   or this App, and no unticked box left in the issue body.

An unmerged decree posts to its own pull request when one is known, never to
the issue. A comment's author is read back and must be the configured App.
"""

import base64
import hashlib
import json
import pathlib
import time

from . import batchstore, decide, raidrecord, worldlog
from .ghx import GhError, require_identity
from .kube import KubeError

LABEL_WAITING = "awaiting-live-check"
LABEL_READY = "ready-for-agent"
INVALID_LINE_CHARS = 600  # one INVALID run's reasons in the runner log
APPROVE_MARK = "<!-- fleet:review v1 verdict="


class CollectError(Exception):
    """Collect cannot continue."""


def decree_status(gh, cfg, rec):
    """('merged-independent' | 'merged' | 'not-on-main', pr number or None, commit or '')."""
    repo, did = cfg.decree_repo, rec["decree_id"]
    path = f"data/decrees/{did}.yaml"
    doc = gh.api(f"repos/{repo}/contents/{path}?ref=main", missing_ok=True)
    if not doc or doc.get("encoding") != "base64":
        return "not-on-main", None, ""
    main_sha = hashlib.sha256(base64.b64decode(doc["content"])).hexdigest()
    if main_sha != rec["decree_sha256"]:
        return "not-on-main", None, ""
    commits = gh.api(f"repos/{repo}/commits?path={path}&sha=main&per_page=1") or []
    commit = commits[0]["sha"] if commits else ""
    prs = gh.api(f"repos/{repo}/commits/{commit}/pulls", missing_ok=True) or []
    pr = next((p for p in prs if p.get("merged_at")), None)
    if not pr:
        return "merged", None, commit
    return (
        ("merged-independent" if _independent(gh, cfg, repo, pr) else "merged"),
        pr["number"],
        commit,
    )


def _decisions(gh, repo, pr):
    """[(time, id, reviewer, 'approve' | 'block' | 'stale')] from formal reviews and markers.

    A COMMENTED review decides nothing. An approval of another commit than the
    head is 'stale': it replaces that reviewer's earlier verdict without approving.
    """
    head, n = pr["head"]["sha"], pr["number"]
    out = []
    for r in gh.reviews(repo, n):
        state = r.get("state")
        if state == "APPROVED":
            kind = "approve" if r.get("commit_id") == head else "stale"
        elif state in ("CHANGES_REQUESTED", "DISMISSED"):
            kind = "block"
        else:
            continue
        out.append(
            (r.get("submitted_at", ""), r.get("id", 0), r["user"]["login"], kind)
        )
    for c in gh.comments(repo, n):
        for line in (c.get("body") or "").splitlines():
            if not line.startswith(APPROVE_MARK):
                continue
            if f"head={head}" not in line:
                kind = "stale"
            else:
                kind = "approve" if "verdict=APPROVE" in line else "block"
            out.append(
                (c.get("created_at", ""), c.get("id", 0), c["user"]["login"], kind)
            )
    return sorted(out)


def _independent(gh, cfg, repo, pr):
    """Each other reviewer's LATEST decision counts; any outstanding block refuses."""
    skip = (pr["user"]["login"], cfg.author_login)
    latest = {}
    for _, _, who, kind in _decisions(gh, repo, pr):
        if who not in skip:
            latest[who] = kind
    kinds = set(latest.values())
    return "approve" in kinds and "block" not in kinds


class Collector:
    def __init__(self, cfg, kube, gh, env=None, out=print, clock=time.time):
        self.cfg, self.kube, self.gh, self.out, self.clock = cfg, kube, gh, out, clock
        self.env = env if env is not None else {}
        self.posted_batches = set()

    # -- step 1: copy
    def fetch(self):
        got = {}
        for cm in self.kube.list("configmaps", selector="eph/verdict"):
            name = cm["metadata"]["name"]
            if not name.startswith(batchstore.RESULT_PREFIX):
                continue
            rid = name[len(batchstore.RESULT_PREFIX) :]
            data = cm.get("data") or {}
            result = batchstore.decode_result(data)
            decree = cm["metadata"]["labels"].get("eph/decree", "") or "unknown"
            p = pathlib.Path(self.cfg.results_dir) / decree / f"{rid}.json"
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(
                json.dumps(
                    {"configmap": name, "created": cm["metadata"].get("creationTimestamp"), "result": result},
                    indent=2, sort_keys=True,
                ),
                encoding="utf-8",
            )  # fmt: skip
            got[rid] = result
        return got

    def keep_raids(self):
        """Add each new raid record to the one map the site reads (#5041).

        The cluster lets the runner only ADD a key there: a patch that names a
        key the map holds is refused whole, so a held one is skipped and each
        new one goes alone. A failure is said and tried again next pass: a
        page's record never holds up a verdict.
        """
        try:
            raids = self.kube.list("configmaps", selector=raidrecord.LABEL)
            if not raids:
                return
            held = self.kube.get("configmaps", raidrecord.ALL).get("data") or {}
        except KubeError as exc:
            self.out(f"raid records not read: {exc}")
            return
        self._say_room(held)
        for cm in raids:
            name = cm["metadata"]["name"]
            run = name[len(raidrecord.NAME) :]
            text = (cm.get("data") or {}).get(raidrecord.KEY)
            if name.startswith(raidrecord.NAME) and text and run not in held:
                self._keep_raid(name, run, text)

    def _say_room(self, held):
        """Say that the map fills up while there is still room for raids.

        The runner may add a record and never take one out, so the oldest leave
        by a change to the map in git, and that needs a word ahead.
        """
        used = sum(len(k.encode()) + len(v.encode()) for k, v in held.items())
        if used * 4 >= raidrecord.MAP_BYTES * 3:
            share = used * 100 // raidrecord.MAP_BYTES
            self.out(
                f"{raidrecord.ALL} holds {len(held)} raids, {share}% of its room: "
                "take the oldest out before it is full"
            )

    def _keep_raid(self, name, run, text):
        if len(text.encode()) > raidrecord.MAX_BYTES:
            self.out(f"{name} is too large for a raid record: not copied")
            return
        try:
            self.kube.patch_merge("configmaps", raidrecord.ALL, {"data": {run: text}})
        except KubeError as exc:
            self.out(f"{name} not copied: {exc}")

    def prune(self):
        """Delete copied posted results, or aged results from decided batches or orphans."""
        known_runs = set()
        decisions = {}
        for did, batch, rec in batchstore.iter_batches(self.cfg.results_dir):
            known_runs.update((rec["decree_id"], run["run_id"]) for run in rec["runs"])
            decision = batchstore.load_decision(self.cfg.results_dir, did, batch)
            if decision is None:
                continue
            if (
                decision.get("outcome") not in decide.OUTCOMES
                or decision["outcome"] == "pending"
            ):
                continue
            for run in rec["runs"]:
                decisions[(rec["decree_id"], run["run_id"])] = decision
        limit = self.cfg.result_keep_days * 86400
        for cm in self.kube.list("configmaps", selector="eph/verdict"):
            name = cm["metadata"]["name"]
            rid = name[len(batchstore.RESULT_PREFIX) :]
            decree = cm["metadata"]["labels"].get("eph/decree", "") or "unknown"
            decision = decisions.get((decree, rid))
            if decision is None and (decree, rid) in known_runs:
                continue
            copy = pathlib.Path(self.cfg.results_dir) / decree / f"{rid}.json"
            if decision is None or not decision.get("posted", False):
                created = cm["metadata"].get("creationTimestamp", "")
                try:
                    age = self.clock() - _epoch(created)
                except ValueError:
                    continue
                if age <= limit:
                    continue
            if name.startswith(batchstore.RESULT_PREFIX) and copy.exists():
                self.kube.delete("configmaps", name)
                self.out(f"pruned {name}")

    # -- step 2 and 3
    def run(self, post=True):
        try:
            self.fetch()
        except KubeError as exc:
            raise CollectError(f"cannot read results: {exc}") from exc
        if post:
            require_identity(self.env)
            self.keep_raids()
        outcomes = {}
        job_cache = {}
        for did, batch, rec in batchstore.iter_batches(self.cfg.results_dir):
            decision = batchstore.load_decision(self.cfg.results_dir, did, batch)
            if decision is not None:
                if post and "posted" not in decision:
                    decision["posted"] = self._was_posted(rec)
                    batchstore.save_decision(self.cfg.results_dir, did, batch, decision)
                continue
            res = batchstore.load_results(self.cfg.results_dir, rec)
            d = decide.decide(rec, res)
            outcomes[rec["batch"]] = d["outcome"]
            self.out(
                f"{rec['decree_id']} batch {rec['batch']}: {d['outcome']} ({d['reason']})"
            )
            # An INVALID run says why in the runner log, not only in a ConfigMap
            # that is pruned once the batch is decided.
            for run in d["runs"]:
                if run["verdict"] == "INVALID":
                    why = "; ".join((res.get(run["run_id"]) or {}).get("reasons") or [])
                    self.out(f"  {run['run_id']} INVALID: {why[:INVALID_LINE_CHARS]}")
            if d["outcome"] == "pending" or not post:
                if post and d["outcome"] == "pending":
                    lost = self._lost_batch_decision(
                        self.cfg.results_dir, did, batch, rec, res, job_cache
                    )
                    if lost is not None:
                        if not self._remove_due_labels(rec):
                            outcomes[rec["batch"]] = "pending"
                            continue
                        outcomes[rec["batch"]] = "unclear"
                        self.out(
                            f"{rec['decree_id']} batch {rec['batch']}: "
                            f"unclear ({lost['notes']})"
                        )
                        batchstore.save_decision(self.cfg.results_dir, did, batch, lost)
                continue
            if post and not self._remove_due_labels(rec):
                outcomes[rec["batch"]] = "pending"
                continue
            notes = self._act(rec, d, res)
            batchstore.save_decision(
                self.cfg.results_dir,
                did,
                batch,
                {
                    "outcome": d["outcome"],
                    "notes": notes,
                    "posted": (rec["decree_id"], rec["batch"]) in self.posted_batches,
                },
            )
        if post:
            try:
                self.prune()
            except KubeError as exc:
                self.out(f"prune skipped: {exc}")
            try:
                worldlog.prune(
                    self.kube, self.clock(), self.cfg.log_keep_days,
                    self.cfg.log_keep_mib, self.out,
                )  # fmt: skip
            except KubeError as exc:
                self.out(f"log prune skipped: {exc}")
        return outcomes

    def _remove_due_labels(self, rec):
        """Take due_label off every ticket this decree serves, or say why not.

        Only when the optional runner setting is set, and only that one label.
        False means the batch must stay undecided so the next tick tries again
        before anything is sent (#4038).
        """
        label = str(getattr(self.cfg, "due_label", "") or "").strip()
        if not label:
            return True
        ok = True
        for entry in self._proves_entries(rec):
            repo, n = entry.get("repo"), entry.get("issue")
            if not repo or not isinstance(n, int):
                continue
            try:
                self.gh.remove_label(repo, n, label)
            except (GhError, KubeError, OSError) as exc:
                ok = False
                self.out(f"due label: could not remove {label} from {repo}#{n}: {exc}")
        return ok

    def _live_job_names(self, cache):
        """The Jobs in the namespace, listed once per collect pass when needed."""
        if "names" not in cache:
            try:
                jobs = self.kube.list("jobs")
                names = set()
                for job in jobs:
                    name = ((job or {}).get("metadata") or {}).get("name")
                    if not isinstance(name, str) or not name:
                        raise ValueError("job list entry has no name")
                    names.add(name)
            except (KubeError, ValueError, TypeError, AttributeError):
                names = None
            cache["names"] = names
        return cache["names"]

    def _lost_batch_decision(self, results_dir, did, batch, rec, res, job_cache):
        """The unclear decision for a batch nothing can ever decide, or None.

        A record older than queue_max_age_seconds (the dispatcher's own
        age-out) holds its decree's slot for ever while it is undecided
        (has_active_submission). It is decided `unclear` here (#4038) when
        every run without a copied result has no Job left in the namespace,
        also when other runs of the batch did copy one. A live Job of a
        missing run, a young record or an unreadable record time decides
        nothing. The Jobs are listed, not read one by one, and a list that
        cannot be had is "I do not know" and decides nothing. The decision
        is a plain `unclear` one, so batchstore.MAX_UNCLEAR_BATCHES keeps
        its usual limit of three.
        """
        try:
            age = (
                self.clock()
                - pathlib.Path(batchstore.record_path(results_dir, did, batch))
                .stat()
                .st_mtime
            )
        except OSError:
            return None
        if age <= self.cfg.queue_max_age_seconds:
            return None
        missing = [run for run in rec["runs"] if run["run_id"] not in res]
        if not missing:
            return None
        names = self._live_job_names(job_cache)
        if names is None:
            return None
        if any(batchstore.job_name(run["run_id"]) in names for run in missing):
            return None
        return {
            "outcome": "unclear",
            "notes": f"no Job left for any run with no copied result "
            f"({len(res)} of {len(rec['runs'])} results copied); "
            "nothing could ever decide it",
            "posted": False,
        }

    def _act(self, rec, d, res):
        status, _pr, commit = decree_status(self.gh, self.cfg, rec)
        notes = []
        outcome = d["outcome"]
        for entry in self._proves_entries(rec):
            repo, issue = entry.get("repo"), entry.get("issue")
            body = decide.render_comment(
                rec, d, res, self.cfg.decree_repo, commit, entry
            )
            if status == "not-on-main":
                target = rec.get("decree_pr")
                if target and outcome != "pending":
                    self._comment_once(self.cfg.decree_repo, target, body, rec)
                notes.append(
                    f"{repo}#{issue}: decree not on the default branch; nothing posted to the issue"
                )
                self._ledger(
                    repo, issue, "unclear", f"{outcome}: decree not merged yet", ""
                )
                continue
            if not isinstance(issue, int):
                notes.append(f"{repo}: no issue number in the decree")
                continue
            notes.append(self._issue(rec, d, entry, body, status, outcome))
        return notes

    def _proves_entries(self, rec):
        """Return normalized issue targets from current and legacy records."""
        return batchstore.normalize_proves(
            rec.get("proves"), self.cfg.decree_repo, rec.get("box", "")
        )

    def _issue(self, rec, d, entry, body, status, outcome):
        repo, n = entry["repo"], entry["issue"]
        evidence = f"{outcome}: {d['reason']}"
        if outcome in ("non-discriminating", "unclear"):
            self._ledger(repo, n, "unclear", evidence, "")
            return f"{repo}#{n}: {outcome}, nothing posted"
        url = self._comment_once(repo, n, body, rec)
        if rec.get("candidate"):
            # Not the realm's build: the evidence stands, no box, label or state moves.
            self._ledger(repo, n, "unclear", f"candidate, {evidence}", url)
            return f"{repo}#{n}: candidate {outcome}, evidence posted, left open"
        if outcome in ("pass-uncontrolled", "underpowered"):
            self._ledger(repo, n, "unclear", f"{outcome}: " + d["statistics"], url)
            return f"{repo}#{n}: {outcome}, evidence posted, left open"
        if outcome == "disproven":
            self.gh.remove_label(repo, n, LABEL_WAITING)
            if self.gh.label_exists(repo, LABEL_READY):
                self.gh.add_label(repo, n, LABEL_READY)
            self._ledger(repo, n, "disproven", evidence, url)
            return f"{repo}#{n}: disproven, left open"
        # proven
        closed, why = self._close(repo, n, entry, status)
        self._ledger(
            repo,
            n,
            "proven",
            evidence + ("" if closed else f" (not closed: {why})"),
            url,
        )
        return f"{repo}#{n}: proven, " + ("closed" if closed else f"left open ({why})")

    def _close(self, repo, n, entry, status):
        if status != "merged-independent":
            return False, "the decree was not merged through an independent approval"
        issue = self.gh.issue(repo, n)
        if issue.get("state") == "closed":
            return False, "already closed"
        if any(
            "epic" in (lb.get("name", "")).lower() for lb in issue.get("labels", [])
        ):
            return False, "an epic is never closed"
        original = issue.get("body") or ""
        body, refusal = batchstore.tick_criterion(original, entry.get("criterion", ""))
        if refusal:
            return False, refusal
        if body != original:
            self.gh.edit_body(repo, n, body)
        if batchstore.unticked(body):
            return False, "unticked boxes remain that this run does not prove"
        self.gh.remove_label(repo, n, LABEL_WAITING)
        self.gh.close_completed(repo, n)
        return True, ""

    def _posted_comment(self, repo, n, rec):
        mark = decide.marker(rec["decree_id"], rec["decree_sha256"])
        rows = [f"| `{run['run_id']}` |" for run in rec["runs"]]
        for c in self.gh.comments(repo, n):
            mine = (c.get("user") or {}).get("login") == self.cfg.author_login
            text = c.get("body") or ""
            if mine and mark in text and rows and all(row in text for row in rows):
                return c
        return None

    def _was_posted(self, rec):
        """Recover posting state for decisions saved before the posted flag existed."""
        targets = [
            (e["repo"], e["issue"])
            for e in self._proves_entries(rec)
            if isinstance(e.get("issue"), int)
        ]
        if rec.get("decree_pr"):
            targets.append((self.cfg.decree_repo, rec["decree_pr"]))
        return any(self._posted_comment(repo, n, rec) for repo, n in targets)

    def _comment_once(self, repo, n, body, rec):
        comment = self._posted_comment(repo, n, rec) or self.gh.comment(repo, n, body)
        self.posted_batches.add((rec["decree_id"], rec["batch"]))
        return comment.get("html_url", "")

    def _ledger(self, repo, n, verdict, evidence, url):
        if not self.cfg.ledger_path:
            return
        line = {
            "repo": repo, "issue": n, "verdict": verdict,
            "evidence": evidence.replace("\n", " ")[:300], "scenario": "", "comment_url": url,
        }  # fmt: skip
        with open(self.cfg.ledger_path, "a", encoding="utf-8", newline="\n") as fh:
            fh.write(json.dumps(line) + "\n")


def _epoch(text):
    from datetime import datetime, timezone

    return (
        datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ")
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )
