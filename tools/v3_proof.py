"""Compare one current screen with its v3 answer, and hold the budget.

A capture is a JSON file taken beside a preview, never committed when it
holds live data:

    {"screen": "now",
     "old": {"requests": [{"path": "/api/eye", "body": {...}}, ...],
             "verdicts": {"realm.tone": "ok", ...},
             "first_paint_ms": 420},
     "new": {"requests": [{"path": "/api/v3/now", "body": {envelope}}],
             "first_paint_ms": 180}}

The old verdicts are named by the person taking the capture, because the
current app derives them in the browser in more than one place. The new
verdicts are extracted here from the v3 envelope itself, so a capture
cannot agree with itself by transcription. Every disagreement is named:
a fact that differs, one side missing it, or the v3 side not measuring it.
A partial envelope never passes, and a missing first paint is reported as
not measured rather than invented, so ``passed`` (verdicts and budgets)
and ``gate_ready`` (passed, with both paints measured) stay different
words. Visual proof is a separate gate this tool does not claim.

Bytes are the canonical JSON the server sends (compact, sorted keys is
not assumed: the body is dumped compact in capture order) and gzip at
level 5, the level the map server uses, with a zero clock so a rerun
measures the same number.

Usage: python3 tools/v3_proof.py capture.json
Prints the report as JSON and exits 1 when the comparison does not pass.
"""

from __future__ import annotations

import gzip
import json
import sys
from collections import Counter

# Ceilings, not measurements. Now and shell keep the caps their own tests
# already hold. The rest are set from full synthetic fixtures in
# tests/test_v3_proof.py (a 172 member roster, a 50 item feed page) with
# headroom for longer names, and a live capture that breaks one is a gate
# finding to argue on the ticket, not a cap to quietly raise here.
BUDGETS = {
    "now": {"requests": 1, "json_bytes": 48_000, "gzip_bytes": 12_000},
    "shell": {"requests": 1, "json_bytes": 3_000, "gzip_bytes": 1_200},
    "guilds": {"requests": 1, "json_bytes": 32_000, "gzip_bytes": 8_000},
    "raid": {"requests": 1, "json_bytes": 48_000, "gzip_bytes": 12_000},
    "runs": {"requests": 1, "json_bytes": 64_000, "gzip_bytes": 16_000},
    "members": {"requests": 1, "json_bytes": 160_000, "gzip_bytes": 32_000},
    "feed": {"requests": 1, "json_bytes": 32_000, "gzip_bytes": 8_000},
}


def _verdict(facts: dict, prefix: str, row) -> None:
    verdict = row.get("verdict") if isinstance(row, dict) else None
    if isinstance(verdict, dict):
        facts[prefix + ".tone"] = verdict.get("tone")
        facts[prefix + ".label"] = verdict.get("label")
    else:
        facts[prefix + ".tone"] = None


def _rows(facts: dict, prefix: str, rows, key: str) -> None:
    if not isinstance(rows, list):
        facts[prefix] = None
        return
    for row in rows:
        if isinstance(row, dict) and row.get(key) is not None:
            _verdict(facts, f"{prefix}.{row[key]}", row)


def _now_facts(data: dict) -> dict:
    facts: dict = {}
    _verdict(facts, "realm", data.get("realm"))
    facts["attention_total"] = data.get("attention_total")
    _rows(facts, "runs", data.get("runs"), "id")
    _rows(facts, "families", data.get("families"), "key")
    guilds = data.get("guilds")
    if not isinstance(guilds, list):
        facts["guilds"] = None
    for row in guilds if isinstance(guilds, list) else ():
        if not isinstance(row, dict) or not row.get("name"):
            continue
        prefix = "guilds.{}".format(row["name"])
        for field in ("stuck", "ghosts", "active_runs"):
            facts[prefix + "." + field] = row.get(field)
        readiness = row.get("readiness")
        facts[prefix + ".readiness_percent"] = (
            readiness.get("total_percent") if isinstance(readiness, dict) else None
        )
    return facts


def _shell_facts(data: dict) -> dict:
    facts: dict = {}
    _verdict(facts, "realm", data.get("realm"))
    attention = data.get("attention") if isinstance(data.get("attention"), dict) else {}
    facts["attention.stuck_members"] = attention.get("stuck_members")
    facts["attention.stalled_families"] = attention.get("stalled_families")
    return facts


def _guilds_facts(data: dict) -> dict:
    facts: dict = {}
    _rows(facts, "guilds", data.get("guilds"), "name")
    return facts


def _raid_facts(data: dict) -> dict:
    facts: dict = {}
    raid = data.get("raid")
    _verdict(facts, "raid", raid)
    gates = raid.get("gates") if isinstance(raid, dict) else None
    for gate in gates if isinstance(gates, list) else ():
        if isinstance(gate, dict) and gate.get("key") is not None:
            facts["raid.gates.{}".format(gate["key"])] = gate.get("state")
    return facts


def _runs_facts(data: dict) -> dict:
    facts: dict = {}
    _rows(facts, "runs", data.get("runs"), "id")
    return facts


def _members_facts(data: dict) -> dict:
    rows = data.get("members")
    if not isinstance(rows, list):
        return {"members.count": None}
    states = Counter(
        row.get("state") for row in rows if isinstance(row, dict) and row.get("state")
    )
    facts = {"members.count": len(rows)}
    facts.update({f"members.{state}": count for state, count in sorted(states.items())})
    return facts


def _feed_facts(data: dict) -> dict:
    items = data.get("items")
    if not isinstance(items, list) or not items:
        return {"feed.returned": None if items is None else 0}
    ids = [row.get("id") for row in items if isinstance(row, dict)]
    return {
        "feed.returned": len(items),
        "feed.first_id": ids[0] if ids else None,
        "feed.last_id": ids[-1] if ids else None,
    }


_EXTRACTORS = {
    "now": _now_facts,
    "shell": _shell_facts,
    "guilds": _guilds_facts,
    "raid": _raid_facts,
    "runs": _runs_facts,
    "members": _members_facts,
    "feed": _feed_facts,
}


def _side(capture: dict, name: str) -> dict:
    side = capture.get(name)
    if not isinstance(side, dict) or not isinstance(side.get("requests"), list):
        raise ValueError(f"capture.{name}.requests must be a list")
    for row in side["requests"]:
        if not isinstance(row, dict) or "body" not in row:
            raise ValueError(f"capture.{name} requests each need a body")
    return side


def _measure(side: dict) -> dict:
    bodies = [
        json.dumps(row["body"], separators=(",", ":"), ensure_ascii=False).encode()
        for row in side["requests"]
    ]
    return {
        "requests": len(bodies),
        "json_bytes": sum(len(body) for body in bodies),
        "gzip_bytes": sum(len(gzip.compress(body, 5, mtime=0)) for body in bodies),
    }


def _disagreements(old: dict, new: dict) -> list:
    rows = []
    for fact in sorted(set(old) | set(new)):
        if fact not in new:
            kind = "missing_new"
        elif fact not in old:
            kind = "missing_old"
        elif new[fact] is None and old[fact] is not None:
            kind = "unknown"
        elif old[fact] != new[fact]:
            kind = "differs"
        else:
            continue
        rows.append(
            {"fact": fact, "kind": kind, "old": old.get(fact), "new": new.get(fact)}
        )
    return rows


def compare(capture: dict) -> dict:
    """The whole report for one capture. Raises ValueError by name."""
    if not isinstance(capture, dict):
        raise ValueError("a capture is a JSON object")
    screen = capture.get("screen")
    if screen not in BUDGETS:
        raise ValueError("screen must be one of {}".format(", ".join(sorted(BUDGETS))))
    old, new = _side(capture, "old"), _side(capture, "new")
    verdicts = old.get("verdicts")
    if not isinstance(verdicts, dict) or not verdicts:
        raise ValueError("capture.old.verdicts must name at least one fact")
    if not new["requests"]:
        raise ValueError("capture.new.requests is empty")
    envelope = new["requests"][0]["body"]
    if not isinstance(envelope, dict) or not isinstance(envelope.get("data"), dict):
        raise ValueError("the first new body must be a v3 envelope with data")
    measured = {"old": _measure(old), "new": _measure(new)}
    failures = [
        f"{key} {measured['new'][key]} over budget {cap}"
        for key, cap in BUDGETS[screen].items()
        if measured["new"][key] > cap
    ]
    disagreements = _disagreements(verdicts, _EXTRACTORS[screen](envelope["data"]))
    partial = bool(envelope.get("partial"))
    paints = {"old": old.get("first_paint_ms"), "new": new.get("first_paint_ms")}
    passed = not failures and not disagreements and not partial
    return {
        "screen": screen,
        "old": measured["old"],
        "new": measured["new"],
        "budget": BUDGETS[screen],
        "budget_failures": failures,
        "disagreements": disagreements,
        "partial": partial,
        "unknowns": envelope.get("unknowns") or [],
        "first_paint_ms": paints,
        "passed": passed,
        "gate_ready": passed
        and all(
            isinstance(v, (int, float)) and not isinstance(v, bool)
            for v in paints.values()
        ),
    }


def main(argv: list) -> int:
    if len(argv) != 2:
        print("usage: v3_proof.py capture.json", file=sys.stderr)
        return 2
    with open(argv[1], encoding="utf-8") as handle:
        report = compare(json.load(handle))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
