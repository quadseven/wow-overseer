"""Shared ephemeral batch store: naming, persistence, proves normalization,
verdict validation, checkbox ticking, and the dispatch fit verdict.

One place so the submitter, the dispatcher, the collector, the decider and
the reporter cannot drift: a run is `<batch>-<arm letter><n>`, its record is
`<results_dir>/<decree>/batch-<batch>.json`, and its judge result is
ConfigMap `eph-result-<run id>`.

Pure Python, standard library only; no cluster needed to import or test.
"""

import hashlib
import json
import pathlib
import re
from dataclasses import dataclass
from typing import TypedDict

RUN_RE = re.compile(r"^(?P<batch>[a-f0-9]{6})-(?P<arm>[ct])(?P<n>[1-9])$")
JOB_RE = re.compile(r"^eph-(?P<run>[a-f0-9]{6}-[ct][1-9])$")
ARM_LETTER = {"control": "c", "treatment": "t"}
ARM_NAME = {"c": "control", "t": "treatment"}
JOB_LABEL_ARM = "eph/arm"
JOB_LABEL_BATCH = "eph/batch"
JOB_LABEL_CLASS = "eph/class"
JOB_LABEL_DECREE = "eph/decree"
JOB_LABEL_REALM = "eph/realm"
JOB_LABEL_RUN = "eph/run"
# On the Jobs of a candidate build: the dispatcher starts them before older ones.
JOB_LABEL_FIRST = "eph/first"
LABEL_WITHDRAW = "eph/withdraw"
BATCH_RE = re.compile(r"^[a-f0-9]{6}$")
LEASE_NAME = "eph-dispatcher"
TEMPLATE_CM = "eph-world-template"


def run_id(batch, arm, n):
    return f"{batch}-{ARM_LETTER[arm]}{n}"


def job_name(rid):
    return f"eph-{rid}"


def result_name(rid):
    return RESULT_PREFIX + rid


def run_cm_name(rid):
    return f"eph-run-{rid}"


def withdraw_name(batch):
    """The request ConfigMap `eph withdraw` writes and the dispatcher reads."""
    return f"eph-withdraw-{batch}"


def parse_run(rid):
    """(batch, arm, n) or None when the id is not one this runner made."""
    m = RUN_RE.match(rid or "")
    return (m["batch"], ARM_NAME[m["arm"]], int(m["n"])) if m else None


def run_of_job(job):
    m = JOB_RE.match(job.get("metadata", {}).get("name", ""))
    return m["run"] if m else None


RESULT_PREFIX = "eph-result-"
_DECREE_ID = re.compile(r"^[a-z0-9]([-a-z0-9]{0,61}[a-z0-9])?$|^[a-z0-9]$")
_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_CHECKBOX = re.compile(r"^(\s*(?:[-*+] |\d+\. )\[)([ xX])(\].*)$")
_BOX = re.compile(r"^(\s*(?:[-*+]|\d+[.)])[ \t]+\[)([ xX])(\](?:[ \t].*)?)$")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})(.*)$")
_HOST = re.compile(r"\b[a-z0-9-]+(?:\.[a-z0-9-]+)+\b", re.IGNORECASE)
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_POD = re.compile(r"\b[a-z0-9-]+-[a-f0-9]{8,10}-[a-z0-9]{5}\b", re.IGNORECASE)
_RUN_NAME = re.compile(r"\beph-[a-f0-9]{6}-[ct][1-9]\b", re.IGNORECASE)
_ROLE_NAME = re.compile(
    r"\b(?:node|pod)\s*(?:name\s*)?[:= ]\s*[a-z0-9-]+", re.IGNORECASE
)

# Batches decided `unclear` before a decree stops coming due (see has_active_submission).
MAX_UNCLEAR_BATCHES = 3


class BatchRecord(TypedDict, total=False):
    """Stored fields shared by the submission and reporting paths."""

    decree_id: str
    batch: str
    decree_sha256: str
    runs: list[dict]
    proves: int | list[dict]
    box: str


class ProvesTarget(TypedDict):
    repo: str | None
    issue: int
    criterion: str


@dataclass(frozen=True)
class FitVerdict:
    """Only a node-local refusal can benefit from ordinary relocation."""

    fits: bool
    reason: str
    never: bool
    node_local: bool = False

    def __bool__(self):
        return self.fits


# -- naming ------------------------------------------------------------------


def batch_dir(results_dir, decree_id):
    """The directory holding one decree's batch and decision records."""
    return pathlib.Path(results_dir) / decree_id


def record_path(results_dir, decree_id, batch):
    """One batch record: `<results_dir>/<decree>/batch-<batch>.json`."""
    return batch_dir(results_dir, decree_id) / f"batch-{batch}.json"


def decision_path(results_dir, decree_id, batch):
    """One batch decision: `<results_dir>/<decree>/decision-<batch>.json`."""
    return batch_dir(results_dir, decree_id) / f"decision-{batch}.json"


# -- persistence -------------------------------------------------------------


def save_batch(results_dir, decree_id, batch, record):
    """Write one batch record as JSON, creating the decree directory."""
    p = record_path(results_dir, decree_id, batch)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    return p


def save_decision(results_dir, decree_id, batch, decision):
    """Write one batch decision as JSON."""
    p = decision_path(results_dir, decree_id, batch)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(decision, indent=2, sort_keys=True), encoding="utf-8")
    return p


def load_batch(results_dir, decree_id, batch) -> BatchRecord | None:
    try:
        return json.loads(
            record_path(results_dir, decree_id, batch).read_text(encoding="utf-8")
        )
    except FileNotFoundError:
        return None


def load_decision(results_dir, decree_id, batch):
    try:
        return json.loads(
            decision_path(results_dir, decree_id, batch).read_text(encoding="utf-8")
        )
    except FileNotFoundError:
        return None


def iter_batches(results_dir, batch=None):
    """Keep the directory and filename separate from the record for identity checks."""
    for path in sorted(pathlib.Path(results_dir).glob(f"*/batch-{batch or '*'}.json")):
        did = path.parent.name
        key = path.stem.removeprefix("batch-")
        record = load_batch(results_dir, did, key)
        if record is not None:
            yield did, key, record


def load_results(results_dir, record, live=None):
    """Prefer live results. An unreadable copy cannot prove a run."""
    results = {}
    for run in record["runs"]:
        rid = run["run_id"]
        if live is not None and rid in live:
            continue
        path = batch_dir(results_dir, record["decree_id"]) / f"{rid}.json"
        try:
            results[rid] = json.loads(path.read_text(encoding="utf-8"))["result"]
        except FileNotFoundError:
            continue
        except (OSError, ValueError, KeyError, TypeError):
            if live is None:
                raise
            results[rid] = {
                "verdict": "INVALID",
                "reasons": ["copied result is unreadable"],
            }
    return results


# -- proves normalization -----------------------------------------------------


def normalize_proves(proves, default_repo=None, box="") -> list[ProvesTarget]:
    """Return normalized issue targets from current and legacy `proves` records.

    A numeric `proves` becomes one entry targeting the default repo. A list of
    dicts is passed through. Anything else yields no entries.
    """
    if isinstance(proves, int) and not isinstance(proves, bool):
        return [
            {
                "repo": default_repo,
                "issue": proves,
                "criterion": box,
            }
        ]
    if isinstance(proves, list):
        return [entry.copy() for entry in proves if isinstance(entry, dict)]
    return []


def has_active_submission(results_dir, decree_id, decree_sha=None):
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
    d = batch_dir(results_dir, decree_id)
    if not (d.is_dir() and any(d.iterdir())):
        return False
    batches = sorted(d.glob("batch-*.json"))
    if not batches:
        return True
    unclear = 0
    for b in batches:
        try:
            outcome = load_decision(
                results_dir, decree_id, b.stem.removeprefix("batch-")
            )["outcome"]
        except (OSError, ValueError, KeyError, TypeError):
            return True
        if _older_version(b, decree_sha):
            continue
        if outcome != "unclear":
            return True
        unclear += 1
    return unclear >= MAX_UNCLEAR_BATCHES


def _older_version(batch, decree_sha):
    """True when the batch record names a decree hash other than the current one."""
    if decree_sha is None:
        return False
    try:
        recorded = json.loads(batch.read_text(encoding="utf-8")).get("decree_sha256")
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(recorded, str) and bool(recorded) and recorded != decree_sha


def decree_hash(text):
    """The `decree_sha256` submit records for this decree text."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


# -- result ConfigMap --------------------------------------------------------


RESULT_CAP_BYTES = 256 * 1024


def result_json(result):
    """JSON text within the ConfigMap cap; trims evidence, never the verdict."""
    doc = json.loads(json.dumps(result, default=str))
    body = json.dumps(doc, sort_keys=True, separators=(",", ":"))
    if len(body.encode("utf-8")) <= RESULT_CAP_BYTES:
        return body

    def shrink_reasons():
        doc["reasons"] = [r[:200] for r in doc.get("reasons", [])[:20]]

    def drop_evidence():
        for a in doc.get("assertions", []):
            a.pop("sample", None)
            a.pop("matched", None)
            a.pop("sql", None)

    def names_only():
        doc["assertions"] = [
            {k: a[k] for k in ("name", "role", "status") if k in a}
            for a in doc.get("assertions", [])
        ]
        doc["acts"] = []

    doc["truncated"] = True
    for a in doc.get("assertions", []):
        a["sample"] = [[str(c)[:100] for c in row] for row in a.get("sample", [])[:3]]
        a["matched"] = [m[:100] for m in a.get("matched", [])[:5]]
    for stage in (lambda: None, shrink_reasons, drop_evidence, names_only):
        stage()
        body = json.dumps(doc, sort_keys=True, separators=(",", ":"))
        if len(body.encode("utf-8")) <= RESULT_CAP_BYTES:
            return body
    return json.dumps({"verdict": doc.get("verdict"), "truncated": True})


def encode_result(result):
    """Encode a judge result dict as ConfigMap data: `result.json` key."""
    return {"verdict": result.get("verdict", ""), "result.json": result_json(result)}


def decode_result(data):
    """Decode ConfigMap data into a judge result dict, INVALID when unreadable."""
    try:
        result = json.loads(data.get("result.json", ""))
    except (ValueError, TypeError):
        result = {"verdict": "INVALID", "reasons": ["result.json is not JSON"]}
    if not isinstance(result, dict):
        return {"verdict": "INVALID", "reasons": ["result.json is not an object"]}
    result.setdefault("verdict", data.get("verdict", "INVALID"))
    return result


# -- verdict validation ------------------------------------------------------


def verdict_for(record, result, run_id):
    """The verdict for one run id, or None when the result is missing."""
    verdict, _, _ = run_verdict(record, result, run_id)
    return None if verdict == "MISSING" else verdict


def run_verdict(record, results, run_id):
    """The verdict, result doc and reasons for one run id.

    Returns `(verdict, result, reasons)`: `"MISSING"` when the run has no
    result, `"INVALID"` when the verdict or decree hash is bad, otherwise the
    stored verdict. `reasons` is the result's `reasons` list (or a refusal).
    """
    result = results.get(run_id)
    if not isinstance(result, dict):
        return "MISSING", None, ["no result received"]
    verdict = result.get("verdict")
    if verdict not in ("PASS", "FAIL", "INVALID") or result.get(
        "decree_sha256"
    ) != record.get("decree_sha256"):
        verdict = "INVALID"
    reasons = result.get("reasons") or []
    if not isinstance(reasons, list):
        reasons = ["result reasons were not a list"]
    return verdict, result, reasons


# -- checkbox ticking --------------------------------------------------------


def _boxes(lines):
    """Yield `(line_index, match)` for every checkbox line outside code fences."""
    fence = ""
    for i, line in enumerate(lines):
        m = _FENCE.match(line)
        if m:
            if not fence:
                fence = m.group(1)
            elif m.group(1).startswith(fence) and not m.group(2).strip():
                fence = ""
            continue
        if fence:
            continue
        box = _BOX.match(line)
        if box:
            yield i, box


def _criterion_key(text):
    return " ".join(str(text).casefold().split()).removeprefix("live:").lstrip()


def tick_criterion(body, criterion):
    """Tick the unique exact criterion, returning the body and a refusal reason."""
    want = _criterion_key(criterion)
    lines = body.split("\n")
    matches = [
        (i, box)
        for i, box in _boxes(lines)
        if want and _criterion_key(box.group(3)[1:]) == want
    ]
    if not matches:
        return body, "no checkbox matches the decree criterion"
    if len(matches) != 1:
        return body, "multiple checkboxes match the decree criterion"
    i, box = matches[0]
    if box.group(2).casefold() == " ":
        lines[i] = box.group(1) + "x" + box.group(3)
    return "\n".join(lines), ""


def unticked(body):
    """Count unticked checkboxes outside code fences."""
    return sum(box.group(2).casefold() == " " for _, box in _boxes(body.split("\n")))


# -- safe text ---------------------------------------------------------------


def safe_reason(reason, private_names=()):
    """A report-safe reason string: collapsed whitespace, private names removed."""
    text = " ".join(str(reason).split()).replace("|", "/")[:500]
    if not text:
        return "[empty reason]"
    if any(
        name and re.search(rf"\b{re.escape(name)}\b", text, re.IGNORECASE)
        for name in private_names
    ):
        return "[reason withheld by privacy guard]"
    if any(
        pattern.search(text) for pattern in (_HOST, _IPV4, _POD, _RUN_NAME, _ROLE_NAME)
    ):
        return "[reason withheld by privacy guard]"
    return text


# -- wanted pairs ------------------------------------------------------------


def wanted_pairs(record):
    """Return equal pair count (or None) and the largest requested arm size."""
    wanted = record.get("runs_wanted") or {"control": 3, "treatment": 3}
    control, treatment = wanted.get("control"), wanted.get("treatment")
    if (
        not isinstance(control, int)
        or isinstance(control, bool)
        or control < 1
        or not isinstance(treatment, int)
        or isinstance(treatment, bool)
        or treatment < 1
    ):
        return (
            None,
            max(
                (
                    v
                    for v in (control, treatment)
                    if isinstance(v, int) and not isinstance(v, bool) and v > 0
                ),
                default=3,
            ),
        )
    return (
        (control if control == treatment else None),
        max(control, treatment),
    )


def report_checkbox(body, target, standard_met, timestamps_complete):
    """(new body, status, the matched box's own text or None)."""
    if not standard_met:
        return body, "standard not met", None
    if not timestamps_complete:
        return body, "missing UTC start time", None
    target = " ".join(str(target).casefold().split())
    matches = []
    lines = body.split("\n")
    for index, line in enumerate(lines):
        m = _CHECKBOX.match(line)
        if not m:
            continue
        text = " ".join(m.group(3)[1:].casefold().split())
        # A prefix must end on a word boundary: `foo` never matches `foobar`.
        if text.startswith(target) and not text[len(target) :][:1].isalnum():
            matches.append((index, m))
    if not matches:
        return body, "no matching checkbox", None
    if len(matches) != 1:
        return body, "ambiguous checkbox prefix", None
    index, match = matches[0]
    box_text = match.group(3)[1:].strip()
    if match.group(2).casefold() == "x":
        return body, "already checked", box_text
    lines[index] = match.group(1) + "x" + match.group(3)
    return "\n".join(lines), "ticked", box_text
