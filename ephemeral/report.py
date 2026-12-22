"""Publish one decree batch as evidence on the issue it names.

This command is intentionally separate from collection: it can add a comment
and tick one uniquely matched checkbox, but it never changes issue state.

A batch that meets the standard opens its comment with a `## Ticket evidence`
section quoting the box and the verdict, so the shared ticket evidence
workflow ticks it and closes the ticket once no box is left. A batch that
falls short posts the table alone, and the ticket stays open.
"""

import datetime as dt
import hashlib
import json

from . import batchstore, collect


class ReportError(Exception):
    """The batch is incomplete or cannot be safely attributed to one issue."""


def _utc(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _evidence_section(box_text, decree_id, batch_label, pair_count):
    """The shared `## Ticket evidence` section for a proven box."""
    return [
        "## Ticket evidence",
        "",
        f"- [x] {box_text}",
        (
            f"  Evidence: decree `{decree_id}` (batch {batch_label}) met its standard: "
            f"every one of {pair_count} control run(s) FAIL and every treatment run PASS, "
            "with UTC start times; the per-run table follows."
        ),
        "",
    ]


def build_report(record, results, job_starts, issue_body, private_names=()):
    """Return the parseable comment, proposed issue body and standard result."""
    if not isinstance(record.get("proves"), int) or isinstance(
        record.get("proves"), bool
    ):
        raise ReportError("batch has no numeric proves issue")
    if record["proves"] < 1:
        raise ReportError("batch proves issue must be positive")
    box = record.get("box")
    if not isinstance(box, str) or not box.strip():
        raise ReportError("batch has no checkbox box text")
    pair_count, rows_expected = batchstore.wanted_pairs(record)
    declared = {
        (run.get("arm"), run.get("n")): run
        for run in record.get("runs", [])
        if isinstance(run, dict)
    }
    rows_to_render = max(
        rows_expected,
        max(
            (n for _, n in declared if isinstance(n, int) and not isinstance(n, bool)),
            default=0,
        ),
    )
    rows, reasons = [], []
    verdicts = {"control": [], "treatment": []}
    for n in range(1, rows_to_render + 1):
        for arm in ("control", "treatment"):
            run = declared.get((arm, n))
            if run is None:
                run = {
                    "arm": arm,
                    "n": n,
                    "run_id": batchstore.run_id(record["batch"], arm, n),
                    "source_batch": "not submitted",
                }
            verdict, result, why = batchstore.run_verdict(
                record, results, run["run_id"]
            )
            if result is None:
                started = _utc(job_starts.get(run["run_id"]))
            else:
                started = _utc(job_starts.get(run["run_id"])) or _utc(
                    result.get("started_at_utc")
                )
            verdicts[arm].append(verdict)
            rows.append(
                {
                    "pair": n,
                    "batch_id": run.get("source_batch", record["batch"]),
                    "arm": arm,
                    "verdict": verdict,
                    "started_at_utc": started or "not recorded",
                }
            )
            for line in why:
                reasons.append(
                    {
                        "pair": n,
                        "batch_id": run.get("source_batch", record["batch"]),
                        "arm": arm,
                        "reason": batchstore.safe_reason(line, private_names),
                    }
                )
    standard_met = bool(
        pair_count
        and len(verdicts["control"]) >= pair_count
        and len(verdicts["treatment"]) >= pair_count
        and all(v == "FAIL" for v in verdicts["control"])
        and all(v == "PASS" for v in verdicts["treatment"])
    )
    timestamps_complete = all(
        row["verdict"] == "MISSING" or row["started_at_utc"] != "not recorded"
        for row in rows
    )
    updated_body, checkbox_status, box_text = batchstore.report_checkbox(
        issue_body, box, standard_met, timestamps_complete
    )
    stable_box_state = (
        "checked"
        if checkbox_status in ("ticked", "already checked")
        else checkbox_status
    )
    state = json.dumps(
        {
            "standard_met": standard_met,
            "timestamps_complete": timestamps_complete,
            "checkbox": stable_box_state,
            "rows": rows,
            "reasons": reasons,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    report_sha = hashlib.sha256(state.encode("utf-8")).hexdigest()[:12]
    batch_ids = record.get("batch_ids") or [record["batch"]]
    batch_label = ",".join(batch_ids)
    marker = (
        f"<!-- eph-report:v1 {record['decree_id']} {record['decree_sha256']} "
        f"{batch_label} {report_sha} -->"
    )
    lines = (
        _evidence_section(box_text, record["decree_id"], batch_label, pair_count)
        if box_text
        else []
    )
    lines += [
        marker,
        "Ephemeral decree batch evidence",
        f"decree_id: {record['decree_id']}",
        f"batch_ids: {batch_label}",
        f"standard: {'met' if standard_met else 'not met'}",
        f"declared_pairs: {pair_count if pair_count else 'unequal or invalid arm counts'}",
        f"timestamps_complete: {'yes' if timestamps_complete else 'no'}",
        f"checkbox: {checkbox_status}",
        "",
        "| pair | batch_id | arm | verdict | started_at_utc |",
        "|---:|---|---|---|---|",
    ]
    lines.extend(
        f"| {row['pair']} | {row['batch_id']} | {row['arm']} | {row['verdict']} | {row['started_at_utc']} |"
        for row in rows
    )
    lines.extend(
        (
            "",
            "Judge reason lines",
            "",
            "| pair | batch_id | arm | reason |",
            "|---:|---|---|---|",
        )
    )
    if reasons:
        lines.extend(
            f"| {row['pair']} | {row['batch_id']} | {row['arm']} | {row['reason']} |"
            for row in reasons
        )
    else:
        lines.append("| - | - | - | none |")
    return {
        "body": "\n".join(lines),
        "updated_issue_body": updated_body,
        "standard_met": standard_met,
        "timestamps_complete": timestamps_complete,
        "checkbox_status": checkbox_status,
        "rows": rows,
    }


class Reporter:
    def __init__(self, cfg, kube, gh, env=None, out=print):
        self.cfg, self.kube, self.gh, self.out = cfg, kube, gh, out
        self.env = env if env is not None else {}

    def run(self, batches, dry_run=False):
        batch_ids = [batches] if isinstance(batches, str) else list(batches)
        if not batch_ids or len(set(batch_ids)) != len(batch_ids):
            raise ReportError("provide one or more distinct batch ids")
        records = []
        for batch in batch_ids:
            if not batchstore.BATCH_RE.fullmatch(batch or ""):
                raise ReportError("each batch must be a six-character hexadecimal id")
            matches = list(batchstore.iter_batches(self.cfg.results_dir, batch))
            if len(matches) != 1:
                raise ReportError(f"batch {batch} record is missing or ambiguous")
            did, _, record = matches[0]
            if record.get("batch") != batch:
                raise ReportError("batch record id does not match the requested batch")
            if record.get("decree_id") != did:
                raise ReportError("batch record decree does not match its directory")
            if not batchstore._DECREE_ID.fullmatch(record.get("decree_id", "")):
                raise ReportError("batch decree id is not label-safe")
            if not batchstore._SHA256.fullmatch(record.get("decree_sha256", "")):
                raise ReportError("batch decree hash is invalid")
            proves = record.get("proves")
            if isinstance(proves, list):
                targets = batchstore.normalize_proves(proves)
                if len(proves) != 1 or len(targets) != 1:
                    raise ReportError("decree must name exactly one issue proof")
                target = targets[0]
                if target.get("repo") != self.cfg.decree_repo:
                    raise ReportError("report target must be in the decree repository")
                record = {
                    **record,
                    "proves": target.get("issue"),
                    "box": target.get("criterion"),
                }
            records.append(record)
        first = records[0]
        if any(
            record.get(field) != first.get(field)
            for record in records[1:]
            for field in ("decree_id", "decree_sha256", "proves", "box", "runs_wanted")
        ):
            raise ReportError("all batches must use the same decree and issue proof")

        results = collect.Collector(self.cfg, self.kube, self.gh, env=self.env).fetch()
        for record in records:
            results.update(
                batchstore.load_results(self.cfg.results_dir, record, results)
            )

        starts, jobs = {}, []
        for batch in batch_ids:
            selected = self.kube.list(
                "jobs", selector=f"{batchstore.JOB_LABEL_BATCH}={batch}"
            )
            jobs.extend(selected)
            for job in selected:
                rid = batchstore.run_of_job(job)
                if rid:
                    starts[rid] = (job.get("status") or {}).get("startTime")

        combined = {**first, "batch_ids": batch_ids, "runs": []}
        pair_index = 0
        for record in records:
            declared = {
                (run.get("arm"), run.get("n")): run
                for run in record.get("runs", [])
                if isinstance(run, dict)
            }
            local_ns = sorted(
                {
                    n
                    for _, n in declared
                    if isinstance(n, int) and not isinstance(n, bool)
                }
            )
            for local_n in local_ns:
                local = []
                for arm in ("control", "treatment"):
                    run = declared.get((arm, local_n))
                    rid = (
                        run["run_id"]
                        if run
                        else batchstore.run_id(record["batch"], arm, local_n)
                    )
                    if rid not in results and starts.get(rid) is None:
                        continue
                    local.append(
                        (arm, run or {"run_id": rid, "arm": arm, "n": local_n})
                    )
                if not local:
                    continue
                pair_index += 1
                for arm in ("control", "treatment"):
                    run = next((r for a, r in local if a == arm), None)
                    if run is None:
                        run = {
                            "run_id": batchstore.run_id(record["batch"], arm, local_n),
                            "arm": arm,
                            "n": pair_index,
                        }
                    else:
                        run = {**run, "n": pair_index}
                    run["source_batch"] = record["batch"]
                    combined["runs"].append(run)

        issue_number = first.get("proves")
        if not isinstance(issue_number, int) or isinstance(issue_number, bool):
            raise ReportError("decree must name one issue by number")
        issue = self.gh.issue(self.cfg.decree_repo, issue_number)
        private_names = tuple(getattr(self.cfg, "nodes", {}).keys()) + tuple(
            job.get("metadata", {}).get("name", "") for job in jobs
        )
        preview = build_report(
            combined, results, starts, issue.get("body") or "", private_names
        )
        self.out(preview["body"])
        if dry_run:
            self.out("dry run: no issue changes made")
            return preview

        target = self.cfg.decree_repo
        if preview["updated_issue_body"] != (issue.get("body") or ""):
            self.gh.edit_body(target, issue_number, preview["updated_issue_body"])
        marker = next(
            line
            for line in preview["body"].splitlines()
            if line.startswith("<!-- eph-report:v1 ")
        )
        already_posted = any(
            marker in (comment.get("body") or "")
            for comment in self.gh.comments(target, issue_number)
        )
        if already_posted:
            self.out("evidence comment already exists")
        else:
            made = self.gh.comment(target, issue_number, preview["body"])
            self.out(made.get("html_url", "evidence comment posted"))
        return preview
