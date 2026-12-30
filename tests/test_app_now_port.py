"""The Stitch port of Now: the /api/v3/now shaping in views/now/data.js.

The ported page reads one v3 payload instead of composing broad reads.
These tests drive the shaping helpers directly: counts come from the
payload's own sources, a source that did not answer yields the worded
not-measured state (null here), never a zero, and the guild foot's counts
are seats at level 60, never "ready".
"""

import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"

NODE = shutil.which("node")
needs_node = unittest.skipIf(NODE is None, "node is not on PATH")

RUN = r"""
const fixture = JSON.parse(process.argv[1]);
const M = await import("./app/views/now/data.js");
const read = { data: fixture.payload, at: 1, error: null, loading: false };
const model = M.nowModel(read);
const out = { model: model !== null };
if (model) {
  out.needs = M.needsCounts(model);
  out.progress = M.guildProgress(model);
  out.watcher = M.watcherLine(model);
  out.head = M.realmHead(model);
}
out.dw = M.doingWaiting(fixture.member || null);
console.log(JSON.stringify(out));
process.exit(0);
"""


def run(fixture):
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp)
        shutil.copytree(APP, root / "app")
        (root / "app" / "package.json").write_text(
            '{"type": "module"}', encoding="utf-8"
        )
        out = subprocess.run(
            [NODE, "--input-type=module", "-e", RUN, json.dumps(fixture)],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
            cwd=root,
        )
    if out.returncode != 0:
        raise AssertionError("node failed: %s" % out.stderr.strip())
    return json.loads(out.stdout.strip().splitlines()[-1])


def milestone(key, label, have, want, measured=True):
    return {
        "key": key,
        "label": label,
        "unit": "seats",
        "have": have,
        "want": want,
        "percent": 0,
        "measured": measured,
        "unread": False,
        "seats_short": max(want - have, 0),
    }


def payload(roster="ok", runs="ok", readiness=None, attention=None):
    readiness = (
        readiness
        if readiness is not None
        else {"Cave": {"state": "ok"}, "Bonkers": {"state": "none"}}
    )
    cave = {
        "name": "Cave",
        "size": 81,
        "online": 81,
        "at_60": 59,
        "stuck": 22,
        "ghosts": 1,
        "levels": {"min": 12, "median": 60, "max": 60},
        "families": ["Grug"],
        "active_runs": 1,
        "readiness": {
            "seats": 40,
            "placed": 40,
            "total_percent": 44,
            "milestones": [
                milestone("C", "40 seats at level 60", 28, 40),
                milestone("F", "Fire resistance and supplies", 0, 40),
            ],
            "top_blocker": "no Attunement to the Core",
            "attempts": [],
        },
    }
    bonkers = {
        "name": "Bonkers",
        "size": 92,
        "online": 92,
        "at_60": 69,
        "stuck": 17,
        "ghosts": 2,
        "levels": {"min": 9, "median": 60, "max": 60},
        "families": ["Zug"],
        "active_runs": None,
        "readiness": None,
    }
    return {
        "generated_at": 1766000000,
        "version": "v3",
        "partial": False,
        "sources": {
            "shell": {"state": "ok"},
            "eye": {"state": "ok"},
            "roster": {"state": roster},
            "runs": {"state": runs},
            "readiness": readiness,
        },
        "unknowns": [],
        "data": {
            "shell": {
                "families": [{"key": "Grug", "names": ["Grug"]}],
                "guilds": [{"name": "Cave", "family": "Grug"}],
            },
            "realm": {
                "verdict": {"tone": "ok", "label": "The realm is answering"},
                "worst_tier": "REALM",
                "tiers": [],
                "strip": [],
                "honest": {},
            },
            "attention": attention if attention is not None else [],
            "attention_total": len(attention) if attention is not None else 0,
            "guilds": [cave, bonkers],
            "runs": [{"id": 7, "live": True}],
            "families": [
                {
                    "key": "Grug",
                    "leader": "Grug",
                    "guild": "Cave",
                    "members": [],
                    "online": 5,
                    "levels": {},
                    "stalled": True,
                    "blocker": "bags full",
                    "since": None,
                    "verdict": {"tone": "bad", "label": "Stalled"},
                }
            ],
            "recent_runs": [],
        },
    }


@needs_node
class TheV3Model(unittest.TestCase):
    def test_counts_come_from_the_payload(self):
        out = run({"payload": payload()})
        self.assertTrue(out["model"])
        self.assertEqual(out["needs"]["stalled"], 1)
        self.assertEqual(out["needs"]["stuck"], 39)
        self.assertEqual(out["needs"]["ghosts"], 3)
        self.assertEqual(out["needs"]["inside"], 1)

    def test_a_failed_roster_source_is_not_measured_never_zero(self):
        out = run({"payload": payload(roster="failed")})
        self.assertIsNone(out["needs"]["stalled"])
        self.assertIsNone(out["needs"]["stuck"])
        self.assertIsNone(out["needs"]["ghosts"])
        # The runs source answered, so its count still stands.
        self.assertEqual(out["needs"]["inside"], 1)

    def test_a_failed_runs_source_is_not_measured_never_zero(self):
        out = run({"payload": payload(runs="failed")})
        self.assertIsNone(out["needs"]["inside"])
        self.assertEqual(out["needs"]["stuck"], 39)

    def test_guild_progress_reads_the_milestones(self):
        out = run({"payload": payload()})
        cave, bonkers = out["progress"]
        self.assertEqual(cave["name"], "Cave")
        self.assertEqual(cave["state"], "ok")
        self.assertEqual(cave["seats_at_60"], {"have": 28, "want": 40})
        self.assertEqual(cave["fire"], {"have": 0, "want": 40})
        self.assertEqual(cave["blocker"], "no Attunement to the Core")
        # Bonkers' readiness source says none: no row is invented for it.
        self.assertEqual(bonkers["state"], "none")

    def test_guild_progress_skips_a_null_guild_row(self):
        p = payload()
        cave, bonkers = p["data"]["guilds"]
        p["data"]["guilds"] = [cave, None, bonkers]
        out = run({"payload": p})
        self.assertEqual([row["name"] for row in out["progress"]], ["Cave", "Bonkers"])
        self.assertEqual(out["progress"][0]["seats_at_60"], {"have": 28, "want": 40})
        self.assertEqual(out["progress"][0]["fire"], {"have": 0, "want": 40})

    def test_guild_progress_failed_readiness_is_not_measured(self):
        p = payload(
            readiness={"Cave": {"state": "failed"}, "Bonkers": {"state": "none"}}
        )
        p["data"]["guilds"][0]["readiness"] = None
        out = run({"payload": p})
        cave = out["progress"][0]
        self.assertEqual(cave["state"], "failed")
        self.assertIsNone(cave["seats_at_60"])

    def test_an_unmeasured_milestone_stays_unmeasured(self):
        p = payload()
        p["data"]["guilds"][0]["readiness"]["milestones"][1]["measured"] = False
        p["data"]["guilds"][0]["readiness"]["milestones"][1]["have"] = None
        out = run({"payload": p})
        self.assertIsNone(out["progress"][0]["fire"])

    def test_watcher_line_is_null_when_attention_is_unknown(self):
        p = payload()
        p["data"]["attention"] = None
        p["data"]["attention_total"] = None
        out = run({"payload": p})
        self.assertIsNone(out["watcher"])

    def test_watcher_line_names_the_top_row(self):
        rows = [
            {
                "id": "a",
                "kind": "ghost",
                "severity": 90,
                "tone": "bad",
                "subject": "Grug",
                "problem": "is a ghost in Stormwind",
                "since": None,
                "guild": "Cave",
                "family": "Grug",
                "to": {"type": "member", "id": "Grug"},
            }
        ]
        out = run({"payload": payload(attention=rows)})
        self.assertIn("Grug", out["watcher"]["text"])
        self.assertIn("ghost", out["watcher"]["text"])
        self.assertEqual(out["watcher"]["href"], "#/m/Grug")
        self.assertEqual(out["watcher"]["total"], 1)

    def test_the_watcher_links_a_run_and_a_family_to_their_own_pages(self):
        for kind, ident, href in (
            ("run", "42", "#/runs/42"),
            ("family", "Tug", "#/now/family/tug"),
            ("planet", "Azeroth", None),
        ):
            row = {"subject": "x", "problem": "y", "to": {"type": kind, "id": ident}}
            out = run({"payload": payload(attention=[row])})
            self.assertEqual(out["watcher"]["href"], href)

    def test_doing_waiting_splits_the_member_line(self):
        member = {
            "line": "Doing: Walking to a vendor on a town errand. "
            "Waiting for: a vendor within reach (for 44 min)."
        }
        out = run({"payload": payload(), "member": member})
        self.assertEqual(out["dw"]["doing"], "Walking to a vendor on a town errand")
        self.assertEqual(out["dw"]["waiting"], "a vendor within reach (for 44 min)")

    def test_doing_waiting_falls_back_to_the_doing_field(self):
        out = run(
            {
                "payload": payload(),
                "member": {"line": "", "doing": "Questing in Badlands"},
            }
        )
        self.assertEqual(out["dw"]["doing"], "Questing in Badlands")
        self.assertIsNone(out["dw"]["waiting"])

    def test_doing_waiting_unknown_member(self):
        out = run({"payload": payload(), "member": None})
        self.assertIsNone(out["dw"])


if __name__ == "__main__":
    unittest.main()
