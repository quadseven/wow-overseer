"""GET /api/v3/server: one verdict over the eye, what is live and upstream.

The seam is the composition: synthetic answers from the three existing
reads in, the envelope a page would draw out. No cluster, database or
GitHub read runs here; the existing handlers are answered by fixtures in
their own documented shapes (apiv2/whats_live.py, apiv2/upstream.py and
eye.py), the way the v3 Now tests answer the roster.
"""

import contextlib
import datetime
import json
import logging
import pathlib
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
with stub_modules(pymysql=PYMYSQL):
    import apiv3
    from apiv3 import server as server_api

NOW = 1_700_000_000


def setUpModule():
    logging.getLogger("apiv3.server").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.server").disabled = False


def iso(at):
    return datetime.datetime.fromtimestamp(at, datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def eye_payload(states=("ON", "ON", "ON", "ON", "ON"), at=NOW, **over):
    names = ("CHARACTER", "FAMILY", "PARTY", "GUILD", "REALM")
    got = {
        "generated_at": datetime.datetime.fromtimestamp(
            at, datetime.timezone.utc
        ).strftime("%Y-%m-%dT%H:%M:%S"),
        "tiers": [
            {
                "tier": name,
                "state": state,
                "hue": "green",
                "value": str(index + 2),
                "headline": "%s headline." % name.title(),
                "switch": "" if state == "ON" else "What would turn it on.",
            }
            for index, (name, state) in enumerate(zip(names, states, strict=True))
        ],
        "strip": [
            {"label": "CHARACTERS", "value": "20"},
            {"label": "IN WORLD", "value": "10"},
            {"label": "FAMILIES", "value": "2"},
            {"label": "GUILDS", "value": "2"},
            {"label": "TIERS ON", "value": "5/5"},
        ],
        "honest": "Every tier is real.",
    }
    got.update(over)
    return got


def live_payload(**over):
    got = {
        "checked_at": iso(NOW - 5),
        "bridge": {
            "commit": "a" * 40,
            "short": "aaaaaaa",
            "digest": "sha256:abc",
            "deployed_at": iso(NOW - 3600),
            "deployed_seconds": NOW - 3600,
            "previous": "b" * 40,
            "ship_pr": 12,
        },
        "realm": {
            "state": "UP",
            "up": True,
            "roll": "build-1",
            "build": "build-1",
            "image_digest": "sha256:def",
            "started_at": iso(NOW - 7200),
            "reported_at": iso(NOW - 60),
            "module_commit": "c" * 40,
            "module_short": "ccccccc",
            "core_revision": "d" * 40,
            "pins": "fresh",
        },
        "prs_state": "ready",
        "prs_checked_at": NOW - 30,
        "window_hours": 48,
        "prs": [
            {
                "repo": "example/overseer",
                "component": "bridge",
                "number": 12,
                "title": "A shipped change",
                "merge_commit": "a" * 40,
                "merge_short": "aaaaaaa",
                "merged_at": iso(NOW - 4000),
                "refs": [9],
                "url": "https://example.com/pull/12",
                "state": "deployed",
            }
        ],
        "unmeasured": {},
    }
    got.update(over)
    return got


def upstream_row(name="core", **over):
    got = {
        "name": name,
        "label": "Core",
        "role": "core",
        "repo": "example/core",
        "branch": "main",
        "pinned": "d" * 12,
        "pin_source": "realm",
        "pinned_at": NOW - 86400,
        "head": "e" * 12,
        "head_at": NOW - 3600,
        "behind": 3,
        "carried": 1,
        "status": "behind",
        "reason": None,
        "checked_at": NOW - 600,
        "stale": False,
        "notable": [{"title": "A notable commit", "tags": []}],
        "counts": {"fix": 1},
        "url": "https://example.com/compare",
    }
    got.update(over)
    return got


def upstream_payload(**over):
    got = {
        "state": "ready",
        "checked_at": NOW - 600,
        "limited_until": None,
        "ttl": 3600,
        "rows": [upstream_row()],
    }
    got.update(over)
    return got


def context(eye=None):
    return SimpleNamespace(
        read=None,
        server=SimpleNamespace(
            eye_reading=(
                (lambda rd=None: eye())
                if callable(eye)
                else (lambda rd=None: eye or eye_payload())
            )
        ),
        shared=None,
    )


@contextlib.contextmanager
def sources(live=None, upstream=None):
    def answer(value, default):
        def read(_query, _ctx):
            if isinstance(value, BaseException):
                raise value
            return 200, value if value is not None else default()

        return read

    with (
        mock.patch.object(
            server_api.live_read, "whats_live", answer(live, live_payload)
        ),
        mock.patch.object(
            server_api.upstream_read,
            "upstream",
            answer(upstream, upstream_payload),
        ),
    ):
        yield


def build(ctx=None, **kw):
    with sources(**kw):
        return server_api.build_server(ctx or context(), NOW)


class TheVerdict(unittest.TestCase):
    def test_the_route_is_served(self):
        self.assertIn("/api/v3/server", apiv3.ROUTES)

    def test_a_healthy_server_is_one_envelope_with_collapsed_sections(self):
        got = build()
        self.assertFalse(got["partial"])
        self.assertEqual(got["unknowns"], [])
        self.assertEqual(
            got["data"]["verdict"],
            {
                "tone": "ok",
                "label": "Realm up",
                "tiers_on": 5,
                "tiers_total": 5,
                "stale": False,
            },
        )
        eye = got["data"]["eye"]
        self.assertEqual(eye["checked_at"], NOW)
        self.assertTrue(all(not row["expanded"] for row in eye["tiers"]))
        # The verdict already counts the tiers, so the strip does not
        # count them again and the eye's recounting sentence stays out.
        self.assertNotIn("TIERS ON", [row["label"] for row in eye["strip"]])
        self.assertNotIn("honest", eye)
        # Drift between rolls is expected, not a fault: behind alone
        # leaves upstream collapsed, with the count still in the read.
        self.assertFalse(got["data"]["whats_live"]["expanded"])
        self.assertFalse(got["data"]["upstream"]["expanded"])
        self.assertEqual(got["data"]["upstream"]["rows"][0]["behind"], 3)
        self.assertEqual(got["data"]["whats_live"]["checked_at"], NOW - 5)
        self.assertEqual(got["data"]["upstream"]["checked_at"], NOW - 600)
        self.assertEqual(got["sources"]["eye"]["checked_at"], NOW)

    def test_the_worst_tier_decides_and_abnormal_tiers_come_first(self):
        ctx = context(eye_payload(("ON", "PARTIAL", "OFF", "ON", "ON")))
        got = build(ctx)
        self.assertEqual(got["data"]["verdict"]["tone"], "bad")
        self.assertEqual(
            got["data"]["verdict"]["label"], "Realm partial: Party off, Family partial"
        )
        tiers = got["data"]["eye"]["tiers"]
        self.assertEqual(
            [row["tier"] for row in tiers],
            ["PARTY", "FAMILY", "CHARACTER", "GUILD", "REALM"],
        )
        self.assertEqual(
            [row["expanded"] for row in tiers], [True, True, False, False, False]
        )

    def test_every_tier_off_is_down_and_a_duplicate_problem_is_said_once(self):
        eye = eye_payload(("OFF",) * 5)
        eye["tiers"].append(dict(eye["tiers"][2]))
        got = build(context(eye))
        self.assertTrue(got["data"]["verdict"]["label"].startswith("Realm down: "))
        self.assertEqual(got["data"]["verdict"]["label"].count("Party"), 1)
        self.assertEqual(got["data"]["verdict"]["tiers_total"], 5)

    def test_an_unknown_tier_state_is_never_green(self):
        got = build(context(eye_payload(("ON", "ON", "WOBBLY", "ON", "ON"))))
        self.assertEqual(got["data"]["verdict"]["tone"], "unknown")
        party = got["data"]["eye"]["tiers"][0]
        self.assertEqual(
            (party["tier"], party["state"], party["expanded"]),
            ("PARTY", "UNKNOWN", True),
        )
        self.assertIn("eye.tiers.PARTY", got["unknowns"])

    def test_a_stale_or_unclocked_eye_is_never_a_live_green(self):
        stale = build(context(eye_payload(at=NOW - 121)))
        self.assertTrue(stale["data"]["verdict"]["stale"])
        self.assertEqual(stale["data"]["verdict"]["tone"], "warn")
        self.assertEqual(stale["data"]["verdict"]["label"], "Realm up (stale eye)")
        unclocked = build(context(eye_payload(generated_at="not a time")))
        self.assertIsNone(unclocked["data"]["eye"]["checked_at"])
        self.assertTrue(unclocked["data"]["verdict"]["stale"])
        self.assertIn("eye.checked_at", unclocked["unknowns"])


class TheSections(unittest.TestCase):
    def test_what_is_live_expands_when_abnormal_without_exception_words(self):
        live = live_payload(
            prs_state="unknown",
            unmeasured={"prs": "GitHub read failed: synthetic secret detail"},
        )
        live["realm"] = dict(live["realm"], state="UNKNOWN", roll="unknown")
        got = build(live=live)
        section = got["data"]["whats_live"]
        self.assertTrue(section["expanded"])
        self.assertEqual(section["unmeasured"], ["prs"])
        self.assertIsNone(section["realm"]["roll"])
        self.assertTrue(got["partial"])
        self.assertIn("whats_live.prs", got["unknowns"])
        self.assertNotIn("synthetic secret detail", json.dumps(got))

    def test_upstream_expands_when_a_row_was_not_measured(self):
        row = upstream_row(
            behind=None,
            status="not measured",
            reason="The realm does not report this pin.",
        )
        got = build(
            upstream=upstream_payload(rows=[row], checked_at=None, state="checking")
        )
        section = got["data"]["upstream"]
        self.assertTrue(section["expanded"])
        self.assertIsNone(section["checked_at"])
        self.assertIsNone(section["rows"][0]["behind"])
        self.assertIn("upstream.core", got["unknowns"])
        self.assertIn("upstream.checked_at", got["unknowns"])

    def test_a_failed_source_is_a_null_section_and_the_rest_still_answers(self):
        got = build(live=OSError("synthetic cluster detail"))
        self.assertIsNone(got["data"]["whats_live"])
        self.assertEqual(got["sources"]["whats_live"]["state"], "failed")
        self.assertTrue(got["partial"])
        self.assertIn("whats_live", got["unknowns"])
        self.assertEqual(got["data"]["verdict"]["tone"], "ok")
        self.assertNotIn("synthetic cluster detail", json.dumps(got))

    def test_a_failed_eye_is_an_unknown_verdict_not_a_green_one(self):
        def eye():
            raise OSError("synthetic eye detail")

        got = build(context(eye))
        self.assertIsNone(got["data"]["eye"])
        self.assertEqual(got["data"]["verdict"]["tone"], "unknown")
        self.assertIsNone(got["data"]["verdict"]["tiers_on"])
        self.assertIn("eye", got["unknowns"])
        self.assertNotIn("synthetic eye detail", json.dumps(got))

    def test_nothing_answering_raises_for_the_shared_503(self):
        def eye():
            raise OSError("synthetic eye detail")

        with self.assertRaises(OSError):
            build(
                context(eye),
                live=OSError("synthetic live detail"),
                upstream=OSError("synthetic upstream detail"),
            )

    def test_malformed_rows_do_not_take_the_read_out(self):
        eye = eye_payload()
        eye["tiers"] = [eye["tiers"][0], "nope", {"state": "ON"}]
        got = build(
            context(eye),
            live=live_payload(prs=["nope", live_payload()["prs"][0]]),
            upstream=upstream_payload(rows=["nope", upstream_row()]),
        )
        self.assertEqual(got["data"]["verdict"]["tiers_total"], 1)
        # Lost tiers are unknown, never a green one-of-one.
        self.assertEqual(got["data"]["verdict"]["tone"], "unknown")
        self.assertIn("eye.tiers", got["unknowns"])
        self.assertEqual(len(got["data"]["whats_live"]["prs"]), 1)
        self.assertEqual(len(got["data"]["upstream"]["rows"]), 1)


class TheMeasuredRead(unittest.TestCase):
    """#4125 asks for one request against the three current reads, and a
    smaller payload. The sizes are the fixture's: 80 pull requests, the
    source cap named in the original read, and 8 upstream rows. The answer
    is smaller because it keeps one row per tier and drops the source
    fields the page does not draw (notable commits, counts, exception words).
    """

    def test_one_build_reads_each_source_once_and_weighs_less(self):
        calls = {"eye": 0, "live": 0, "upstream": 0}
        prs = [
            {
                "component": "bridge",
                "number": index,
                "title": "Change %d" % index,
                "state": "deployed",
                "merged_at": iso(NOW - index),
                "url": "https://example.com/pull/%d" % index,
                "body": "x" * 40,
            }
            for index in range(1, 81)
        ]
        rows = [
            upstream_row(
                name="pin-%d" % index, notable=[{"title": "n", "tags": ["fix"]}]
            )
            for index in range(8)
        ]
        live = live_payload(prs=prs)
        board = upstream_payload(rows=rows)

        def eye_read(rd=None):
            calls["eye"] += 1
            return eye_payload()

        def live_read(_query, _ctx):
            calls["live"] += 1
            return 200, live

        def board_read(_query, _ctx):
            calls["upstream"] += 1
            return 200, board

        with (
            mock.patch.object(server_api.live_read, "whats_live", live_read),
            mock.patch.object(server_api.upstream_read, "upstream", board_read),
        ):
            got = server_api.build_server(context(eye_read), NOW)
        self.assertEqual(calls, {"eye": 1, "live": 1, "upstream": 1})
        sources = (
            len(json.dumps(eye_payload()))
            + len(json.dumps(live))
            + len(json.dumps(board))
        )
        answer = len(json.dumps(got))
        self.assertLess(answer, sources)
        self.assertNotIn("notable", json.dumps(got["data"]["upstream"]))
        self.assertEqual(len(got["data"]["whats_live"]["prs"]), 80)
        self.assertEqual(len(got["data"]["upstream"]["rows"]), 8)


if __name__ == "__main__":
    unittest.main()
