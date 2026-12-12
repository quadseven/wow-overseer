"""The cutover proof harness: one capture in, every disagreement named.

Fixtures are synthetic and fixture-scoped. They pin the harness and the
budget ceilings, never a live realm number: a live capture is taken beside
the preview at gate time and is not committed.
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))

import v3_proof


def envelope(data, partial=False, unknowns=()):
    return {
        "generated_at": 1_700_000_000,
        "version": "synthetic",
        "partial": partial,
        "sources": {"roster": {"state": "failed" if partial else "ok"}},
        "unknowns": list(unknowns),
        "data": data,
    }


def capture(screen, data, verdicts, partial=False, unknowns=(), new_requests=None):
    return {
        "screen": screen,
        "old": {
            "requests": [
                {"path": "/api/eye", "body": {"tiers": []}},
                {"path": "/api/v2/roster", "body": {"members": []}},
            ],
            "verdicts": verdicts,
            "first_paint_ms": None,
        },
        "new": {
            "requests": new_requests
            or [
                {"path": "/api/v3/" + screen, "body": envelope(data, partial, unknowns)}
            ],
            "first_paint_ms": None,
        },
    }


NOW = {
    "realm": {"verdict": {"tone": "ok", "label": "Realm healthy"}},
    "attention_total": 2,
    "runs": [{"id": 7, "verdict": {"tone": "warn", "label": "Stalled"}}],
    "families": [{"key": "fam", "verdict": {"tone": "bad", "label": "Stalled"}}],
    "guilds": [
        {
            "name": "Alpha",
            "stuck": 1,
            "ghosts": 0,
            "active_runs": 1,
            "readiness": {"total_percent": 62},
        }
    ],
}
NOW_FACTS = {
    "realm.tone": "ok",
    "realm.label": "Realm healthy",
    "attention_total": 2,
    "runs.7.tone": "warn",
    "runs.7.label": "Stalled",
    "families.fam.tone": "bad",
    "families.fam.label": "Stalled",
    "guilds.Alpha.stuck": 1,
    "guilds.Alpha.ghosts": 0,
    "guilds.Alpha.active_runs": 1,
    "guilds.Alpha.readiness_percent": 62,
}


class Comparison(unittest.TestCase):
    def test_agreeing_now_passes_budgets_but_is_not_gate_ready_without_paint(self):
        report = v3_proof.compare(capture("now", NOW, NOW_FACTS))
        self.assertTrue(report["passed"], report)
        self.assertEqual(report["disagreements"], [])
        self.assertEqual(report["old"]["requests"], 2)
        self.assertEqual(report["new"]["requests"], 1)
        self.assertGreater(report["new"]["json_bytes"], report["new"]["gzip_bytes"])
        # No browser measured a paint, so no gate may call this ready.
        self.assertEqual(report["first_paint_ms"], {"old": None, "new": None})
        self.assertFalse(report["gate_ready"])

    def test_every_disagreement_is_named_with_its_kind(self):
        facts = dict(NOW_FACTS, **{"realm.tone": "bad", "runs.9.tone": "ok"})
        del facts["attention_total"]
        report = v3_proof.compare(capture("now", NOW, facts))
        self.assertFalse(report["passed"])
        kinds = {row["fact"]: row["kind"] for row in report["disagreements"]}
        self.assertEqual(kinds["realm.tone"], "differs")
        self.assertEqual(kinds["runs.9.tone"], "missing_new")
        self.assertEqual(kinds["attention_total"], "missing_old")

    def test_partial_and_unknown_never_pass_as_healthy(self):
        data = {
            "realm": None,
            "attention_total": None,
            "runs": None,
            "families": None,
            "guilds": None,
        }
        report = v3_proof.compare(
            capture("now", data, {"realm.tone": "ok"}, partial=True, unknowns=["realm"])
        )
        self.assertFalse(report["passed"])
        self.assertTrue(report["partial"])
        self.assertEqual(report["unknowns"], ["realm"])
        self.assertIn("unknown", {row["kind"] for row in report["disagreements"]})

    def test_a_second_screen_read_breaks_the_request_budget(self):
        body = envelope(NOW)
        report = v3_proof.compare(
            capture(
                "now",
                NOW,
                NOW_FACTS,
                new_requests=[
                    {"path": "/api/v3/now", "body": body},
                    {"path": "/api/v2/roster", "body": {}},
                ],
            )
        )
        self.assertFalse(report["passed"])
        self.assertTrue(any("requests" in row for row in report["budget_failures"]))

    def test_bad_captures_are_refused_by_name(self):
        for bad in ({}, {"screen": "nope"}, capture("now", NOW, {})):
            with self.assertRaises(ValueError):
                v3_proof.compare(bad)

    def test_a_malformed_capture_is_always_a_value_error(self):
        # compare promises one refusal type, so a caller catching ValueError
        # hears about every malformed capture, not only some of them.
        no_requests = capture("now", NOW, NOW_FACTS)
        no_requests["old"]["requests"] = {}
        no_data = capture(
            "now", NOW, NOW_FACTS, new_requests=[{"path": "/api/v3/now", "body": {}}]
        )
        cases = (
            ([], "a capture is a JSON object"),
            (no_requests, r"capture\.old\.requests must be a list"),
            (no_data, "the first new body must be a v3 envelope with data"),
        )
        for bad, message in cases:
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(ValueError, message),
            ):
                v3_proof.compare(bad)


class Screens(unittest.TestCase):
    """Each available v3 screen extracts its own verdicts and fits its cap."""

    def cases(self):
        member = {
            "name": "Member%03d",
            "state": "progressing",
            "level": 60,
            "zone": "Synthetic Zone",
            "activity": {"doing": "questing", "line": "a synthetic line of work"},
            "top_problem": None,
        }
        members = [dict(member, name=member["name"] % n) for n in range(172)]
        items = [
            {"id": f"item-{n}", "kind": "level", "text": f"synthetic event {n}"}
            for n in range(50)
        ]
        return {
            "shell": (
                {
                    "realm": {"verdict": {"tone": "ok", "label": "Realm healthy"}},
                    "attention": {"stuck_members": 3, "stalled_families": 1},
                },
                {
                    "realm.tone": "ok",
                    "realm.label": "Realm healthy",
                    "attention.stuck_members": 3,
                    "attention.stalled_families": 1,
                },
            ),
            "guilds": (
                {
                    "guilds": [
                        {
                            "name": "Alpha",
                            "verdict": {
                                "tone": "warn",
                                "label": "1 raid milestone short",
                            },
                        }
                    ]
                },
                {
                    "guilds.Alpha.tone": "warn",
                    "guilds.Alpha.label": "1 raid milestone short",
                },
            ),
            "raid": (
                {
                    "raid": {
                        "verdict": {
                            "tone": "unknown",
                            "label": "Raid milestones not fully measured",
                        },
                        "gates": [{"key": "A", "state": "not_measured"}],
                    }
                },
                {
                    "raid.tone": "unknown",
                    "raid.label": "Raid milestones not fully measured",
                    "raid.gates.A": "not_measured",
                },
            ),
            "runs": (
                {"runs": NOW["runs"], "status": "live"},
                {"runs.7.tone": "warn", "runs.7.label": "Stalled"},
            ),
            "members": (
                {"members": members, "shared_blockers": []},
                {"members.count": 172, "members.progressing": 172},
            ),
            "feed": (
                {"items": items, "page": {"returned": 50}},
                {
                    "feed.returned": 50,
                    "feed.first_id": "item-0",
                    "feed.last_id": "item-49",
                },
            ),
        }

    def test_each_screen_agrees_and_fits(self):
        for screen, (data, facts) in self.cases().items():
            with self.subTest(screen=screen):
                report = v3_proof.compare(capture(screen, data, facts))
                self.assertTrue(report["passed"], report)
                self.assertLessEqual(
                    report["new"]["json_bytes"], v3_proof.BUDGETS[screen]["json_bytes"]
                )

    def test_an_oversized_answer_breaks_its_payload_budget(self):
        data = dict(NOW, padding="x" * 60000)
        report = v3_proof.compare(capture("now", data, NOW_FACTS))
        self.assertFalse(report["passed"])
        self.assertTrue(any("json_bytes" in row for row in report["budget_failures"]))


if __name__ == "__main__":
    unittest.main()
