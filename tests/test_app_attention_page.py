"""The Attention page (#/attention): every family, member and run that needs a
look. Rendered under node from canned reads, the way test_app_guilds_page.py
renders the Guilds page.
"""

import json
import unittest

from test_app_run_lead import render

READ = "/api/v3/attention"
WALL = "/api/wall"


def row(kind, subject, **over):
    to = {"run": "run", "stalled_family": "family"}.get(kind, "member")
    got = {
        "id": "%s:%s" % (kind, subject),
        "kind": kind,
        "severity": 2,
        "tone": "bad",
        "subject": subject,
        "problem": subject + " problem",
        "since": 1_700_000_000,
        "guild": "Cave",
        "family": subject if kind == "stalled_family" else "",
        "to": {"type": to, "id": subject},
        "zone": "Felwood",
    }
    got.update(over)
    return got


def family(key, *names, **over):
    got = {
        "key": key,
        "stalled": False,
        "verdict": {"tone": "ok", "label": "Moving"},
        "members": [
            {
                "name": n,
                "class": "Warrior",
                "level": 60,
                "lead": i == 0,
                "life": "alive",
                "zone": "Barrens",
                "doing": n + " walks",
            }
            for i, n in enumerate(names)
        ],
    }
    got.update(over)
    return got


def page(rows, families=(), query=None, phone=False, wall=None, **over):
    data = {
        "attention": rows,
        "attention_total": None if rows is None else len(rows),
        "families": list(families),
        "runs": [],
        "recent_runs": [],
    }
    data.update(over)
    script = """
const c = Object.assign(ctx("attention", {}, %s), { query: %s, isPhone: %s });
console.log(JSON.stringify(String(M.default.render(c))));
""" % (
        json.dumps({READ: {"data": data}, WALL: wall or {"members": []}}),
        json.dumps(query or {}),
        "true" if phone else "false",
    )
    return render("views/attention.js", script, hash_="#/attention")


class TheAttentionPage(unittest.TestCase):
    def test_each_kind_is_counted_and_listed_under_its_own_heading(self):
        out = page(
            [
                row("run", "42"),
                row("stalled_family", "Tug"),
                row("stuck", "Pokka", **{"class": "Hunter", "level": 25}),
                row("ghost", "Ezzo", since=None),
                row("dead", "Glob", since=None),
            ]
        )
        self.assertIn(
            "1 family stalled, 1 run needs a look, 1 member stuck, 2 ghosts or corpses.",
            out,
        )
        for heading in ("Stalled (2)", "Stuck (1)", "Ghosts (2)"):
            self.assertIn(heading, out)
        for href in ("#/runs/42", "#/now/family/tug", "#/m/Pokka", "#/m/Ezzo"):
            self.assertIn('href="%s"' % href, out)
        self.assertIn("Hunter 25", out)

    def test_a_stalled_family_shows_what_each_member_does(self):
        out = page([row("stalled_family", "Tug")], [family("Tug", "Tug", "Ot")])
        self.assertIn("Tug walks", out)
        self.assertIn("Ot walks", out)

    def test_an_empty_list_says_so_and_an_unread_one_never_does(self):
        empty = page([])
        for said in ("No family and no run is stalled.", "No member is stuck."):
            self.assertIn(said, empty)
        unread = page(None, runs=None)
        self.assertIn("the world did not answer", unread)
        self.assertNotIn("No member is stuck.", unread)
        self.assertIn("not measured", unread)

    def test_a_half_read_says_there_may_be_more(self):
        out = page([row("stuck", "Pokka")], attention_total=None)
        self.assertIn("there may be more", out)

    def test_a_phone_shows_the_first_members_until_asked_for_all(self):
        rows = [row("stuck", "Member%02d" % i) for i in range(12)]
        short = page(rows, phone=True)
        self.assertIn("Stuck (12)", short)
        self.assertNotIn("Member08", short)
        self.assertIn('href="#/attention?all=1"', short)
        self.assertIn("Member11", page(rows, phone=True, query={"all": "1"}))
        self.assertIn("Member11", page(rows))

    def test_a_client_that_was_not_read_is_neither_up_nor_down(self):
        wall = {
            "members": [
                {"name": "Grug", "class": "Warrior", "client": {"connected": True}},
                {"name": "Zug", "class": "Warrior", "client": {"connected": False}},
                {"name": "Tug", "class": "Warrior", "client": None},
            ]
        }
        out = page([], wall=wall)
        self.assertIn("1 of 3 connected", out)
        for word in ("Connected", "Down", "Not measured"):
            self.assertIn(">%s</span>" % word, out)


if __name__ == "__main__":
    unittest.main()
