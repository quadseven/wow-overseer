"""The Runs page (#/runs): every guild run in one place, each in the group it
belongs to. Rendered under node from canned reads, the way
test_app_run_lead.py renders the run page; the grouping is called directly
with a fixed `now`.
"""

import datetime
import json
import unittest

from test_app_run_lead import render
from test_app_shell import REALM, node_module

NOW = 1_800_000_000


def at(seconds_ago):
    when = datetime.datetime.fromtimestamp(NOW - seconds_ago, datetime.timezone.utc)
    return when.strftime("%Y-%m-%d %H:%M:%S")


def boss(name, killed_ago=None):
    return {
        "entry": 1,
        "name": name,
        "killed": killed_ago is not None,
        "at": at(killed_ago) if killed_ago is not None else None,
        "by": None,
    }


def run(id_, ago, **over):
    row = {
        "id": id_,
        "guild": "Cave",
        "place": "Dire Maul",
        "proposer": "Bork",
        "run_state": "inside",
        "state": "inside",
        "members": [{"name": "Bork", "seat": "tank", "class": "warrior", "level": 60}],
        "bosses_done": 0,
        "bosses_total": 5,
        "deaths": 0,
        "seconds_inside": ago,
        "created_at": at(ago),
        "ended_at": "",
        "lines": [],
    }
    row.update(over)
    return row


def grouped(active, recent=()):
    script = """
const g = M.groups(%s, %s, %d);
console.log(JSON.stringify(Object.fromEntries(Object.entries(g).map(([k, v]) => [k, v.map((r) => r.id)]))));
""" % (json.dumps(active), json.dumps(list(recent)), NOW)
    return render("views/runs.js", script, hash_="#/runs")


class TheRunsGroups(unittest.TestCase):
    def test_a_run_with_no_boss_down_for_over_40_minutes_is_stalled(self):
        got = grouped([run(1, 39 * 60), run(2, 41 * 60)])
        self.assertEqual((got["inside"], got["stalled"]), ([1], [2]))

    def test_a_named_kill_restarts_the_clock(self):
        fresh = run(1, 7200, bosses_done=1, bosses=[boss("A", 600), boss("B")])
        old = run(2, 7200, bosses_done=1, bosses=[boss("A", 3000), boss("B")])
        got = grouped([fresh, old])
        self.assertEqual((got["inside"], got["stalled"]), ([1], [2]))

    def test_counted_kills_without_names_are_never_called_stalled(self):
        """No kill time is on record, so the page cannot say how long ago."""
        unnamed = run(1, 7200, bosses_done=5, bosses_total=6, bosses=[])
        unread = run(2, 7200, bosses_done=5, bosses_total=6)
        got = grouped([unnamed, unread])
        self.assertEqual((got["inside"], got["stalled"]), ([1, 2], []))

    def test_a_queued_run_is_forming(self):
        got = grouped([run(1, 60, run_state="queued", state="queued")])
        self.assertEqual((got["inside"], got["forming"]), ([], [1]))

    def test_finished_holds_the_last_24_hours_only(self):
        back = [
            run(1, 9000, run_state="cleared", state="ended", ended_at=at(3600)),
            run(2, 99000, run_state="cleared", state="ended", ended_at=at(90000)),
        ]
        self.assertEqual(grouped([], back)["finished"], [1])

    def test_finished_runs_read_newest_first(self):
        back = [
            run(1, 9000, run_state="cleared", state="ended", ended_at=at(3600)),
            run(2, 9000, run_state="cleared", state="ended", ended_at=at(60)),
        ]
        self.assertEqual(grouped([], back)["finished"], [2, 1])

    def test_a_read_filled_by_the_day_says_there_may_be_more(self):
        day = run(1, 9000, state="ended", ended_at=at(3600))
        older = run(2, 99000, state="ended", ended_at=at(90000))
        script = "console.log(JSON.stringify([%s].map((l) => M.backCount(l, %d))));" % (
            ", ".join(json.dumps(x) for x in ([day], [day, older], [])),
            NOW,
        )
        got = render("views/runs.js", script, hash_="#/runs")
        self.assertEqual(got, ["1 or more", "1", "0"])


class TheFamiliesNotInARun(unittest.TestCase):
    def test_a_family_with_a_seated_member_is_in_a_run(self):
        script = """
const fams = [{key: "Grug", members: [{name: "Bork"}]}, {key: "Zug", members: [{name: "Zug"}]}];
console.log(JSON.stringify(M.familiesOut(fams, %s).map((f) => f.key)));
""" % json.dumps([run(1, 60)])
        self.assertEqual(render("views/runs.js", script, hash_="#/runs"), ["Zug"])


class TheRunsPage(unittest.TestCase):
    def page(self, reads):
        script = """
const c = ctx("runs", {}, %s);
console.log(JSON.stringify({html: String(M.default.render(c)), reads: M.default.reads(c)}));
""" % json.dumps(reads)
        return render("views/runs.js", script, hash_="#/runs")

    def test_each_run_out_now_is_read_for_its_bosses(self):
        got = self.page({"/api/guildruns": {"active": [run(7, 60)], "recent": []}})
        self.assertIn("/api/v2/run?id=7", got["reads"])

    def test_a_card_names_the_next_boss_and_links_the_run_and_its_seats(self):
        named = run(7, 60, bosses_done=1, bosses=[boss("Guard A", 30), boss("Guard B")])
        got = self.page(
            {
                "/api/guildruns": {"active": [run(7, 60)], "recent": []},
                "/api/v2/run?id=7": {"run": named},
            }
        )["html"]
        self.assertIn('href="#/runs/7"', got)
        self.assertIn('href="#/m/Bork"', got)
        self.assertIn('<span class="rn-next">Guard B</span>', got)
        self.assertIn("Guard A", got)

    def test_an_unread_family_list_is_said_not_measured(self):
        got = self.page({"/api/guildruns": {"active": [], "recent": []}})["html"]
        self.assertIn("families in no run: not measured", got)
        self.assertNotIn("families tracked", got)

    def test_every_guild_keeps_a_link_to_its_own_runs(self):
        got = self.page({"/api/guildruns": {"active": [], "recent": []}})["html"]
        self.assertIn('href="#/guilds/cave/runs"', got)
        self.assertIn('href="#/guilds/bonkers/runs"', got)


class TheRunsRoute(unittest.TestCase):
    def test_runs_is_a_page_and_no_longer_one_guilds_tab(self):
        got = node_module(
            "router.js",
            'console.log(JSON.stringify(["#/runs", "#/runs/391"].map((h) => M.resolve(M.parse(h)))));',
            realm=REALM,
        )
        self.assertEqual(got[0], {"view": "runs", "section": "runs", "params": {}})
        self.assertEqual(got[1]["view"], "run")


if __name__ == "__main__":
    unittest.main()
