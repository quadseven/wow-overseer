"""The Guilds page (#/guilds): both guilds' Molten Core readiness, seat by seat.
Rendered under node from canned reads, the way test_app_runs_page.py renders
the Runs page.
"""

import json
import unittest

from test_app_run_lead import render
from test_app_shell import REALM, node_module

CAVE = "/api/v2/ragnaros?guild=cave"
BONKERS = "/api/v2/ragnaros?guild=bonkers"


def seat(name, **over):
    row = {
        "name": name,
        "class": "Warrior",
        "seat": "tank",
        "level": 60,
        "class_quests": True,
        "attuned": True,
        "fire_resistance": 0,
    }
    row.update(over)
    return row


def page(cave, bonkers=None, query=None, phone=False):
    """The page's HTML and its reads, with a road answer for each guild."""
    script = """
const c = Object.assign(ctx("guilds", {}, %s), { query: %s, isPhone: %s });
console.log(JSON.stringify({ html: String(M.default.render(c)), reads: M.default.reads(c) }));
""" % (
        json.dumps({CAVE: {"roster": cave}, BONKERS: {"roster": bonkers}}),
        json.dumps(query or {}),
        "true" if phone else "false",
    )
    return render("views/guilds.js", script, hash_="#/guilds")


class TheReadinessRule(unittest.TestCase):
    def test_ready_needs_all_four_and_an_unread_number_never_counts(self):
        rows = [
            seat("a"),
            seat("b", level=59),
            seat("c", class_quests=False),
            seat("d", attuned=None),
            seat("e", fire_resistance=None),
        ]
        got = node_module(
            "models/core.js",
            "console.log(JSON.stringify(%s.map(M.coreReady)));" % json.dumps(rows),
        )
        self.assertEqual(got, [True, False, False, False, False])


class TheGuildsPage(unittest.TestCase):
    def test_a_card_counts_its_ready_seats_and_each_thing_asked(self):
        rows = [seat("Grug"), seat("Bork", attuned=False), seat(None)]
        out = page([rows])["html"]
        self.assertIn("1 / 3 ready", out)
        for label, have in (("At 60", 2), ("Class quests", 2), ("Attuned", 1)):
            with self.subTest(label=label):
                cell = out.split('<span class="gl-k">%s</span><span' % label, 1)[1]
                self.assertIn(">%d<" % have, cell[:60])
        self.assertIn('href="#/m/Bork"', out)
        self.assertIn("Open seat", out)

    def test_an_unread_answer_is_never_drawn_as_missing(self):
        out = page([[seat("Grug", class_quests=None, fire_resistance=None)]])["html"]
        self.assertIn("not measured", out)
        self.assertNotIn(">Missing<", out)

    def test_a_guild_with_no_lineup_gets_a_link_and_no_card(self):
        out = page([[seat("Grug")]], bonkers=None)["html"]
        self.assertEqual(out.count('class="gl-card"'), 1)
        self.assertIn('No raid lineup:</span><a href="#/guilds/bonkers">', out)

    def test_a_phone_shows_the_family_first_and_the_rest_when_asked(self):
        groups = [[seat("Grug")], [seat("Brug"), seat("Bonk")]]
        first = page(groups, phone=True)["html"]
        self.assertNotIn("Brug", first)
        self.assertIn('href="#/guilds?guild=cave">The other 2 seats of Cave', first)
        asked = page(groups, query={"guild": "cave"}, phone=True)["html"]
        self.assertIn("Brug", asked)
        self.assertIn("Brug", page(groups)["html"])

    def test_the_bare_address_opens_both_guilds(self):
        got = node_module(
            "router.js",
            'console.log(JSON.stringify(M.resolve(M.parse("#/guilds"))));',
            realm=REALM,
        )
        self.assertEqual(got["view"], "guilds")
        self.assertEqual(page([[seat("Grug")]])["reads"], [CAVE, BONKERS])


if __name__ == "__main__":
    unittest.main()
