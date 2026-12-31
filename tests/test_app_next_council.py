"""The Council preview at #/next/council: one family sitting and its consensus (#4126).

Router and view are the public seams, run under node like the other app
tests. Fixtures are synthetic and follow apiv3/council.py. The unit is one
sitting in speaking order, not a time-paged feed.
"""

import json
import pathlib
import unittest

from test_app_flagship import needs_node
from test_app_shell import node_module

HERE = pathlib.Path(__file__).resolve().parent.parent
AT_SEC = 1700000000
NOW_MS = 1700000600000  # 10 minutes after AT_SEC * 1000

REALM = {
    "families": [
        {"key": "Grug", "names": ["Brun", "Pella"]},
        {"key": "Zug", "names": ["Durg"]},
    ],
    "guilds": [{"name": "Alphaguild", "family": "Grug"}],
}
GRUG_PATH = "/api/v3/council?family=Grug"
ZUG_PATH = "/api/v3/council?family=Zug"


def thought(ident=1, **over):
    row = {
        "who": "Brun",
        "hue": "gold",
        "text": "We should raid.",
        "at": "2031-03-10T12:00:00Z",
        "thought_id": ident,
    }
    row.update(over)
    return row


def consensus(**over):
    row = {
        "label": "DECIDED BY THE COUNCIL",
        "decision": "Run Molten Core.",
        "beneficiary": "Brun",
        "kind": "raid",
        "proposer": "Brun",
        "spoke": 2,
        "speakers": ["Brun", "Pella"],
        "silent": [],
        "family": 2,
        "who_line": "Brun proposed; Pella spoke.",
        "when_line": "5m ago",
        "in_effect": True,
        "next_line": "Muster at eight.",
        "sitting": [],
        "older": [],
        "at": "2031-03-10T12:00:00Z",
    }
    row.update(over)
    return row


def council_data(**over):
    data = {
        "family": "Grug",
        "families": ["Grug", "Zug"],
        "title": "Grug's family, Horde",
        "faction": "Horde",
        "members": ["Brun", "Pella"],
        "holds_council": True,
        "state": "sitting",
        "note": "",
        "quiet": "",
        "undecided": "",
        "sitting": {
            "lines": [thought()],
            "spoke": ["Brun"],
            "first_thought_id": 1,
            "last_thought_id": 1,
            "may_be_cut": False,
        },
        "consensus": consensus(),
        "source": {"rows": 1, "limit": 2000, "at_limit": False},
    }
    data.update(over)
    return data


def envelope(data, **over):
    row = {
        "generated_at": AT_SEC,
        "version": "x",
        "partial": False,
        "sources": {"council": {"state": "ok", "checked_at": AT_SEC}},
        "unknowns": [],
        "data": data,
    }
    row.update(over)
    return row


def render(
    query=None, payloads=None, now_ms=NOW_MS, setup="", realm=REALM, **read_over
):
    reads = {}
    default_payloads = (
        payloads if payloads is not None else {GRUG_PATH: envelope(council_data())}
    )
    for path, payload in default_payloads.items():
        read = {
            "data": payload,
            "at": AT_SEC * 1000,
            "error": None,
            "failures": 0,
            "loading": False,
            "saved": False,
        }
        read.update(read_over)
        reads[path] = read
    script = (
        "const reads = %s; const asked = [];\n"
        "const ctx = { params: {}, query: %s, now: %s, "
        "get(p) { asked.push(p); return reads[p]; } };\n"
        "const declared = M.default.reads(ctx);\n"
        "const markup = String(M.default.render(ctx));\n"
        "console.log(JSON.stringify({ declared, asked, markup, css: M.default.css, title: M.default.title() }));"
        % (json.dumps(reads), json.dumps(query or {}), json.dumps(now_ms))
    )
    return node_module("views/nextcouncil.js", script, setup=setup, realm=realm)


@needs_node
class NextCouncilRoute(unittest.TestCase):
    def test_route_is_separate_non_cutover_and_rejects_extra_segments(self):
        script = (
            "const out = {\n"
            "  sections: M.SECTIONS,\n"
            "  council: M.resolve(M.parse('#/next/council')),\n"
            "  family: M.resolve(M.parse('#/next/council?family=Zug')),\n"
            "  extra: M.resolve(M.parse('#/next/council/sub')),\n"
            "};\n"
            "console.log(JSON.stringify(out));"
        )
        out = node_module("router.js", script)
        self.assertNotIn("next", out["sections"])
        self.assertEqual(
            out["council"], {"view": "nextcouncil", "section": "", "params": {}}
        )
        self.assertEqual(out["family"]["view"], "nextcouncil")
        self.assertEqual(out["extra"]["view"], "notfound")

    def test_opening_preview_makes_one_family_read_and_44px_controls(self):
        out = render()
        self.assertEqual(out["declared"], [GRUG_PATH])
        self.assertEqual(out["asked"], [GRUG_PATH])
        self.assertEqual(out["css"], ["views/nextcouncil.css"])
        css = (HERE / "app/views/nextcouncil.css").read_text(encoding="utf-8")
        self.assertIn("min-height: 44px", css)
        self.assertIn("overflow-wrap: anywhere", css)
        self.assertIn("min-width: 0", css)

    def test_family_switch_reads_that_family_and_offers_the_roster(self):
        out = render(
            query={"family": "Zug"},
            payloads={
                ZUG_PATH: envelope(
                    council_data(family="Zug", title="Zug's family", members=["Durg"])
                )
            },
        )
        self.assertEqual(out["declared"], [ZUG_PATH])
        self.assertIn("Grug", out["markup"])
        self.assertIn("Zug", out["markup"])


@needs_node
class NextCouncilSittingAndConsensus(unittest.TestCase):
    def test_sitting_lines_carry_recorded_thought_identity_and_consensus_is_drawn(self):
        out = render()
        markup = out["markup"]
        self.assertIn('data-thought="1"', markup)
        self.assertIn("We should raid.", markup)
        self.assertIn("DECIDED BY THE COUNCIL", markup)
        self.assertIn("Run Molten Core.", markup)
        self.assertIn("Brun proposed; Pella spoke.", markup)

    def test_cap_and_cut_sitting_are_labeled_honestly(self):
        payload = envelope(
            council_data(
                source={"rows": 2000, "limit": 2000, "at_limit": True},
                sitting={
                    "lines": [thought()],
                    "spoke": ["Brun"],
                    "first_thought_id": 1,
                    "last_thought_id": 1,
                    "may_be_cut": True,
                },
            ),
            unknowns=["sitting.earlier_lines", "council.older_sittings"],
        )
        out = render(payloads={GRUG_PATH: payload})
        markup = out["markup"]
        self.assertIn("Earlier lines of this sitting are", markup)
        self.assertIn("Older sittings are", markup)
        self.assertIn("2000 of 2000 source rows read", markup)


@needs_node
class NextCouncilStatesAndSafety(unittest.TestCase):
    def test_null_families_says_not_measured_never_empty_transcript(self):
        payload = envelope(
            council_data(
                families=None, sitting=None, consensus=None, state=None, members=None
            ),
            partial=True,
            sources={"council": {"state": "failed", "checked_at": AT_SEC}},
            unknowns=["families", "sitting", "consensus", "state", "members"],
        )
        out = render(payloads={GRUG_PATH: payload})
        self.assertIn("not measured", out["markup"])
        self.assertNotIn("No sitting", out["markup"])

    def test_no_council_and_quiet_states_use_their_own_words(self):
        no_council = envelope(
            council_data(
                state="no_council",
                holds_council=False,
                note="Grug holds no council.",
                sitting={
                    "lines": [],
                    "spoke": [],
                    "first_thought_id": None,
                    "last_thought_id": None,
                    "may_be_cut": False,
                },
                consensus=None,
            )
        )
        out = render(payloads={GRUG_PATH: no_council})
        self.assertIn("Grug holds no council.", out["markup"])

        quiet = envelope(
            council_data(
                state="quiet",
                quiet="The council is quiet.",
                sitting={
                    "lines": [],
                    "spoke": [],
                    "first_thought_id": None,
                    "last_thought_id": None,
                    "may_be_cut": False,
                },
                consensus=None,
            )
        )
        out = render(payloads={GRUG_PATH: quiet})
        self.assertIn("The council is quiet.", out["markup"])

    def test_saved_and_failed_refresh_states_show_age_against_render_clock(self):
        saved_out = render(saved=True, at=NOW_MS - 300_000, now_ms=NOW_MS)
        self.assertIn("Saved copy (5m ago).", saved_out["markup"])
        failed_out = render(error="timeout", at=NOW_MS - 120_000, now_ms=NOW_MS)
        self.assertIn("Latest read failed (2m ago).", failed_out["markup"])

    def test_hostile_text_is_escaped(self):
        evil = '<script>alert("x")</script>'
        payload = envelope(
            council_data(
                sitting={
                    "lines": [thought(1, who=evil, text=evil)],
                    "spoke": [evil],
                    "first_thought_id": 1,
                    "last_thought_id": 1,
                    "may_be_cut": False,
                },
                consensus=consensus(decision=evil, who_line=evil),
            )
        )
        out = render(payloads={GRUG_PATH: payload})
        markup = out["markup"]
        self.assertNotIn("<script>", markup)
        self.assertIn("&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;", markup)


@needs_node
class NextCouncilMeasuredPayload(unittest.TestCase):
    def test_a_full_sitting_preview_consumes_a_payload_under_budget(self):
        lines = [
            thought(n, text="A spoken line of the test realm.") for n in range(1, 61)
        ]
        payload = envelope(
            council_data(
                sitting={
                    "lines": lines,
                    "spoke": ["Brun"],
                    "first_thought_id": 1,
                    "last_thought_id": 60,
                    "may_be_cut": False,
                }
            )
        )
        raw = json.dumps(payload, separators=(",", ":")).encode()
        print(f"council preview fixture: 60 lines v3 {len(raw)} json bytes")
        self.assertLess(len(raw), 20000)
        out = render(payloads={GRUG_PATH: payload})
        self.assertIn('data-thought="60"', out["markup"])
        self.assertIn('data-thought="1"', out["markup"])


if __name__ == "__main__":
    unittest.main()
