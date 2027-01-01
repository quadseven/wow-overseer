"""The Test raids page (#5041): every card is a test server's, gaps say so."""

import json
import re
import unittest

from test_app_flagship import needs_node
from test_app_shell import node_module

READ = "/api/v3/test-raids"


def raid(**over):
    row = {
        "id": "abc123-t1",
        "test_server": True,
        "guild": "The <Testers>",
        "place": "Molten Core",
        "started_at": "2026-01-01T00:01:00Z",
        "members": [
            {"name": "Aldo", "class": "Warrior", "duty": "main tank"},
            {"name": "Borka", "class": "Shaman", "duty": "healer"},
            {"name": "Cilla", "class": "Mage", "duty": "caster"},
            {"name": "Dorn", "class": None, "duty": None},
        ],
        "bosses": [{"name": "Lucifron", "at": "2026-01-01T00:11:00Z", "deaths": 0}],
        "deaths": 3,
        "end": {
            "kind": "wiped",
            "at": "2026-01-01T00:31:00Z",
            "boss": "Gehennas",
            "deaths": 3,
            "why": "The raid wiped at Gehennas: 3 died in the same second.",
        },
    }
    row.update(over)
    return row


def render(raids, **read):
    payload = {
        "generated_at": 1767225600,
        "partial": False,
        "sources": {"records": {"state": "ok", "unreadable": read.pop("broken", 0)}},
        "unknowns": [],
        "data": {"raids": raids},
    }
    entry = {"data": payload, "error": None, "failures": 0, "saved": False, **read}
    return node_module(
        "views/testraids.js",
        "const r = %s; const ctx = {params: {}, query: {}, get: (k) => r[k]};\n"
        "console.log(JSON.stringify({s: M.default.render(ctx).s,"
        " reads: M.default.reads(ctx)}));" % json.dumps({READ: entry}),
    )


@needs_node
class TestRaidsPage(unittest.TestCase):
    def test_route_is_its_own_page(self):
        got = node_module(
            "router.js",
            "console.log(JSON.stringify(['#/test-raids', '#/test-raids/x']"
            ".map((h) => M.resolve(M.parse(h)).view)));",
        )
        self.assertEqual(["testraids", "notfound"], got)

    def test_every_card_says_test_server(self):
        got = render([raid(), raid(id="abc123-c1")])
        self.assertEqual([READ], got["reads"])
        cards = re.findall(r"<article.*?</article>", got["s"], re.S)
        self.assertEqual(2, len(cards))
        self.assertTrue(all("TEST SERVER" in c for c in cards))

    def test_the_raid_is_told(self):
        out = render([raid()])["s"]
        self.assertIn("The &lt;Testers&gt; in Molten Core", out)
        self.assertIn("Lucifron", out)
        self.assertIn("10 min in; no deaths", out)
        self.assertIn("Ended in a wipe at Gehennas", out)
        self.assertIn("3 died in the same second", out)
        for title in ("Tanks", "Healers", "Damage", "Duty not recorded"):
            self.assertRegex(out, title + r' <span class="tr-num">1<')

    def test_the_boss_that_wiped_the_raid_stands_in_the_list(self):
        for bosses in ([], None, raid()["bosses"]):
            out = render([raid(bosses=bosses)])["s"]
            rows = re.findall(r'<li class="tr-boss".*?</li>', out, re.S)
            self.assertIn("Gehennas", rows[-1])
            self.assertIn("not defeated", rows[-1])
            self.assertIn("30 min in; 3 deaths", rows[-1])
            # It is no kill: the count of the defeated stays the record's own.
            self.assertEqual(len(bosses or ()), out.count(">defeated<"))
        for end in (
            None,
            dict(raid()["end"], boss=None),
            dict(raid()["end"], kind="time"),
        ):
            self.assertNotIn("not defeated", render([raid(end=end)])["s"])

    def test_the_times_say_whose_clock_they_are(self):
        self.assertIn("Times are in your own time zone.", render([raid()])["s"])

    def test_what_is_missing_says_not_recorded(self):
        gone = dict.fromkeys(
            ("guild", "place", "started_at", "members", "bosses", "deaths", "end")
        )
        out = render([raid(**gone)])["s"]
        self.assertGreaterEqual(out.count("not recorded"), 8)
        for wrong in ("null", "undefined", "NaN", "Invalid", ">0<"):
            self.assertNotIn(wrong, out)

    def test_no_answer_is_not_no_raid(self):
        out = render(None)["s"]
        self.assertIn("does not mean that no raid was run", out)
        self.assertIn("No test raid has been recorded yet", render([])["s"])

    def test_a_record_that_could_not_be_read_is_named(self):
        self.assertIn("1 record could not be read", render([raid()], broken=1)["s"])

    def test_nothing_leads_into_the_live_history(self):
        out = render([raid()])["s"]
        self.assertNotIn("chronicle", out.lower())
        self.assertNotIn("href=", out)


if __name__ == "__main__":
    unittest.main()
