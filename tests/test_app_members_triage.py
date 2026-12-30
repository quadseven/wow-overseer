"""Members triage (app/views/members.js): the sticky triage bar with its
summary line and the gear and level band chips, gear problem badges on the
cards, and stuck members grouped by family with the shared blocker stated
once. Run under node with fixture reads, the same harness as
test_table_sort.py.
"""

import json
import pathlib
import shutil
import subprocess
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent.parent
APP = HERE / "app"

PAGE = """
globalThis.window = {setTimeout: (f) => f(), addEventListener() {}};
globalThis.location = {hash: START};
globalThis.history = {replaceState: (_s, _t, url) => { location.hash = url; }};
globalThis.document = {querySelector: () => null, addEventListener() {}};
function el() {
  return {innerHTML: "", value: "", textContent: "", on: {}, focused: false,
    addEventListener(t, f) { this.on[t] = f; }, querySelector: (s) => main.querySelector(s), querySelectorAll: () => [],
    setAttribute() {}, focus() { this.focused = true; }};
}
const els = new Map();
const main = {querySelector: (s) => { if (!els.has(s)) els.set(s, el()); return els.get(s); }, querySelectorAll: () => []};
function button(attrs) {
  return {getAttribute: (n) => (n in attrs ? attrs[n] : null), hasAttribute: (n) => n in attrs};
}
function click(wrap, attrs) { main.querySelector(wrap).on.click({target: {closest: () => button(attrs)}}); }
function ctx(tab, reads) {
  return {view: "members", section: "members", params: {tab}, query: {}, hash: START, isPhone: false,
    get: (p) => (p in reads ? {data: reads[p], at: 1, error: null} : {data: undefined, at: 0, error: null, loading: true})};
}
"""


def run(start, script):
    """Run `script` with the app copied to a module package; V is the view."""
    with tempfile.TemporaryDirectory() as tmp:
        root = pathlib.Path(tmp) / "app"
        shutil.copytree(APP, root)
        (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
        code = ("const START = %s;\n%s\nconst V = (await import(%s)).default;\n%s") % (
            json.dumps(start),
            PAGE,
            json.dumps((root / "views" / "members.js").as_uri()),
            script,
        )
        out = subprocess.run(
            [shutil.which("node"), "--input-type=module", "-e", code],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    if out.returncode != 0:
        raise AssertionError(out.stderr)
    return json.loads(out.stdout)


def render(start="#/members"):
    script = (
        "const c = ctx(undefined, %s);\nconsole.log(JSON.stringify(V.render(c).s));"
    ) % (json.dumps(READS),)
    return run(start, script)


def member(
    name,
    level,
    cls,
    guild,
    zone,
    family="",
    lead=False,
    stuck=False,
    since=None,
    blocker="",
    step="questing",
    life="alive",
    online=True,
):
    return {
        "name": name,
        "level": level,
        "class": cls,
        "guild": guild,
        "zone": zone,
        "family": family,
        "lead": lead,
        "stuck": stuck,
        "since": since,
        "blocker": blocker,
        "step": step,
        "life": life,
        "online": online,
    }


SHARED_GRUG = "no quest, level or gear change for the family"
SHARED_ZUG = "town errand, no vendor within reach"

ROSTER = {
    "checked_at": 100000,
    "basis": "",
    "families": {"Grug": ["Grug", "Bork", "Og"], "Zug": ["Zug", "Zork"]},
    "stalled_families": [
        {
            "leader": "Grug",
            "members": ["Grug", "Bork", "Og"],
            "since": 96820,
            "blocker": SHARED_GRUG,
        },
        {
            "leader": "Zug",
            "members": ["Zug", "Zork"],
            "since": 82000,
            "blocker": SHARED_ZUG,
        },
    ],
    "members": [
        member(
            "Grug",
            60,
            "Warrior",
            "Cave",
            "Stormwind",
            family="Grug",
            lead=True,
            stuck=True,
            since=96820,
            blocker=SHARED_GRUG,
            step="Walking to the vendor",
        ),
        member(
            "Bork",
            60,
            "Rogue",
            "Cave",
            "Stormwind",
            family="Grug",
            stuck=True,
            since=96820,
            blocker=SHARED_GRUG,
            step="Waiting on Grug to move on",
        ),
        member(
            "Og",
            59,
            "Mage",
            "Cave",
            "Stormwind",
            family="Grug",
            stuck=True,
            since=96820,
            blocker=SHARED_GRUG,
            step="Waiting on Grug to move on",
        ),
        member(
            "Zug",
            60,
            "Warrior",
            "Bonkers",
            "Silverpine Forest",
            family="Zug",
            lead=True,
            stuck=True,
            since=82000,
            blocker=SHARED_ZUG,
            step="Walking a town errand",
        ),
        member(
            "Zork",
            60,
            "Druid",
            "Bonkers",
            "Silverpine Forest",
            family="Zug",
            stuck=True,
            since=82000,
            blocker=SHARED_ZUG,
            step="Waiting on Zug",
        ),
        member("Loner", 39, "Shaman", "Hollow", "The Barrens", step="questing"),
        member(
            "Ghosty",
            50,
            "Priest",
            "Rumble",
            "Tirisfal Glades",
            life="ghost",
            online=False,
            step="",
        ),
    ],
}


def gear(
    name, level, cls, guild, avg, worn, empty, weapon, weakest, flags, verdict=None
):
    return {
        "name": name,
        "level": level,
        "class": cls,
        "guild": guild,
        "role": "",
        "avg_item_level": avg,
        "worn": worn,
        "of": 17,
        "empty": empty,
        "empty_slots": [],
        "weapon": weapon,
        "weakest": weakest,
        "weakest_verdict": verdict,
        "gold": None,
        "presence": "online",
        "online": True,
        "life": "alive",
        "flags": flags,
        "strip": [],
    }


GUILDGEAR = {
    "empty_warn": 6,
    "empty_warn_level": 20,
    "slots": 17,
    "guilds": [
        {
            "name": "Cave",
            "members": [
                gear(
                    "Grug",
                    60,
                    "Warrior",
                    "Cave",
                    54,
                    17,
                    0,
                    True,
                    {
                        "slot": "trinket 1",
                        "item_level": 30,
                        "name": "Charm",
                        "entry": 1,
                    },
                    [],
                    verdict={
                        "slot": "feet",
                        "item_level": 45,
                        "shortfall": 15,
                        "flagged": False,
                    },
                ),
                gear(
                    "Bork",
                    60,
                    "Rogue",
                    "Cave",
                    50,
                    16,
                    1,
                    True,
                    {"slot": "hands", "item_level": 52, "name": "Gloves", "entry": 2},
                    [],
                ),
                gear("Og", 59, "Mage", "Cave", 48, 17, 0, True, None, []),
            ],
        },
        {
            "name": "Bonkers",
            "members": [
                gear(
                    "Zug",
                    60,
                    "Warrior",
                    "Bonkers",
                    52,
                    17,
                    0,
                    True,
                    {
                        "slot": "off hand",
                        "item_level": 40,
                        "name": "Shield",
                        "entry": 3,
                    },
                    [],
                    verdict={
                        "slot": "off hand",
                        "item_level": 40,
                        "shortfall": 20,
                        "flagged": True,
                    },
                ),
                gear(
                    "Zork",
                    60,
                    "Druid",
                    "Bonkers",
                    50,
                    17,
                    0,
                    True,
                    {"slot": "chest", "item_level": 50, "name": "Vest", "entry": 4},
                    [],
                ),
            ],
        },
        {
            "name": "Hollow",
            "members": [
                gear(
                    "Loner",
                    39,
                    "Shaman",
                    "Hollow",
                    19,
                    7,
                    10,
                    False,
                    {"slot": "waist", "item_level": 5, "name": "Cord", "entry": 5},
                    ["no weapon", "10 empty"],
                    verdict={
                        "slot": "waist",
                        "item_level": 5,
                        "shortfall": 34,
                        "flagged": True,
                    },
                ),
            ],
        },
        {
            "name": "Rumble",
            "members": [
                gear("Ghosty", 50, "Priest", "Rumble", 44, 17, 0, True, None, []),
            ],
        },
    ],
}

READS = {"/api/v2/roster": ROSTER, "/api/guildgear": GUILDGEAR}


def card_of(markup, name):
    """The one card chunk (of the cards grid) that links to `name`."""
    for chunk in markup.split('<div class="card ro-card')[1:]:
        if ('href="#/m/' + name + '"') in chunk:
            return chunk
    raise AssertionError("no card for " + name + " in " + markup[:400])


def family_cards(roster=ROSTER, start="#/members"):
    """The family card chunks of the page, one per family."""
    reads = dict(READS, **{"/api/v2/roster": roster})
    script = (
        "const c = ctx(undefined, %s);\nconsole.log(JSON.stringify(V.render(c).s));"
    ) % (json.dumps(reads),)
    page = run(start, script).split('data-region="roster"', 1)[0]
    return page.split('<section class="fm-card"')[1:]


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheFamilyCards(unittest.TestCase):
    def test_each_family_has_a_card_with_its_members_in_order(self):
        cards = family_cards()
        self.assertEqual(len(cards), 2)
        for card, names in zip(cards, ROSTER["families"].values(), strict=True):
            self.assertIn("<h3>%s family</h3>" % names[0], card)
            links = [c.split('"', 1)[0] for c in card.split('href="#/m/')[1:]]
            self.assertEqual(links, names)
        self.assertIn("Waiting on Grug to move on", cards[0])
        self.assertIn("Rogue 60 | Stormwind", cards[0])

    def test_a_stalled_family_says_how_long_and_why(self):
        moving = dict(ROSTER, stalled_families=ROSTER["stalled_families"][:1])
        grug, zug = family_cards(moving)
        self.assertIn("Stalled 53m", grug)
        self.assertIn(SHARED_GRUG, grug)
        self.assertNotIn("Stalled", zug)
        self.assertNotIn(SHARED_ZUG, zug)
        self.assertIn("Moving on", zug)

    def test_a_filtered_page_goes_straight_to_the_list(self):
        for query in ("stuck=1", "guild=cave", "q=og", "lvl=50-59"):
            with self.subTest(query=query):
                self.assertEqual(family_cards(start="#/members?" + query), [])


def region(markup):
    return markup.split('data-region="roster"', 1)[1]


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheCardBadges(unittest.TestCase):
    def test_a_member_with_gear_problems_wears_the_badges(self):
        card = card_of(render(), "Loner")
        self.assertIn("No weapon", card)
        self.assertIn("10 empty", card)
        self.assertIn("Weakest: waist, ilvl 5", card)

    def test_a_far_behind_slot_badges_without_a_server_flag(self):
        # Zug is fully worn with a weapon, but his off hand is 20 item
        # levels behind his level: the weakest badge still shows.
        card = card_of(render(), "Zug")
        self.assertIn("Weakest: off hand, ilvl 40", card)

    def test_the_badge_follows_the_member_pages_verdict(self):
        # #3372: Grug's lowest piece is a trinket 30 levels behind, which the
        # armory does not judge; the server's verdict (feet, 15 behind) is not
        # flagged, so the card shows no weakest badge, as the member page
        # shows no weakest tag.
        self.assertNotIn("Weakest", card_of(render(), "Grug"))

    def test_a_healthy_member_has_no_badge_row(self):
        out = render()
        self.assertNotIn("ro-badges", card_of(out, "Grug"))
        self.assertNotIn("ro-badges", card_of(out, "Bork"))
        # Only Loner and Zug carry a badge row in the whole list.
        self.assertEqual(region(out).count('class="ro-badges"'), 2)

    def test_the_card_fact_line_is_level_class_guild_zone(self):
        card = card_of(render(), "Loner")
        self.assertIn("L39 Shaman · Hollow · The Barrens", card)
        self.assertNotIn("L39 Shaman | Hollow", card)


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheTriageBar(unittest.TestCase):
    def test_the_summary_line_counts_the_roster(self):
        out = render()
        self.assertIn("<b>5 stuck</b>", out)
        self.assertIn("<b>1</b> dead or ghost", out)
        self.assertIn("<b>1</b> flagged for empty slots", out)
        self.assertIn("of 7", out)

    def test_the_gear_problems_chip_filters_to_flagged_members(self):
        out = render("#/members?gear=1")
        self.assertIn('data-chip="gear"', out)
        body = region(out)
        self.assertIn("Loner", body)
        self.assertNotIn("Grug", body)
        self.assertNotIn("Zug", body)

    def test_guild_chips_cover_every_guild_on_the_roster(self):
        out = render()
        for slug in ("cave", "bonkers", "hollow", "rumble"):
            self.assertIn('data-chip="' + slug + '"', out)

    def test_a_level_band_chip_sets_the_level_filter(self):
        script = (
            "const c = ctx(undefined, %s);\nconst first = V.render(c).s;\nV.after(main, c);\n"
            "click('.ro-wrap', {'data-band': '50-59'});\n"
            "console.log(JSON.stringify({first, hash: location.hash,"
            " body: main.querySelector('[data-region=roster]').innerHTML}));"
        ) % (json.dumps(READS),)
        got = run("#/members", script)
        self.assertIn('data-band="50-59"', got["first"])
        self.assertIn("lvl=50-59", got["hash"])
        self.assertIn('href="#/m/Og"', got["body"])
        self.assertIn('href="#/m/Ghosty"', got["body"])
        self.assertNotIn('href="#/m/Grug"', got["body"])
        self.assertNotIn('href="#/m/Loner"', got["body"])


class TheStuckGrouping(unittest.TestCase):
    """With the Stuck chip on, members group by family and each family's
    shared blocker is stated once, in the family header."""

    def _sections(self, out):
        region = out.split('<div data-region="roster">', 1)[1]
        cards_part, table_part = region.split('<div class="card ro-table">', 1)
        return cards_part, table_part

    def test_family_headers_carry_the_shared_blocker_once(self):
        out = render("#/members?stuck=1")
        cards_part, table_part = self._sections(out)
        for part in (cards_part, table_part):
            self.assertIn("Grug&#39;s family", part)
            self.assertIn("Zug&#39;s family", part)
            self.assertIn("Stalled 53m", part)
            self.assertIn("Stalled 5h 0m", part)
            self.assertEqual(2, part.count("Shared blocker, stated once: "))
            self.assertEqual(1, part.count(SHARED_GRUG))
            self.assertEqual(1, part.count(SHARED_ZUG))

    def test_grouped_members_show_their_step_not_the_blocker(self):
        out = render("#/members?stuck=1")
        cards_part, _ = self._sections(out)
        self.assertIn("Walking to the vendor", cards_part)
        self.assertIn("Waiting on Zug", cards_part)
        self.assertNotIn('class="muted ro-blocker"', cards_part)

    def test_without_the_stuck_chip_there_is_no_grouping(self):
        out = render("#/members")
        cards_part, _ = self._sections(out)
        self.assertNotIn("Grug&#39;s family", out)
        self.assertNotIn("Shared blocker, stated once: ", out)
        # Ungrouped, each stuck member's card still carries its own blocker.
        self.assertEqual(3, cards_part.count(SHARED_GRUG))


class TheTriageCss(unittest.TestCase):
    """The triage bar sticks while the list scrolls, and a card blocker is
    clamped to two lines."""

    CSS = (APP / "views" / "members.css").read_text(encoding="utf-8")

    def _rule(self, selector):
        return self.CSS.split(selector + " {", 1)[1].split("}", 1)[0]

    def test_the_triage_bar_is_sticky(self):
        rule = self._rule(".ro-triage")
        self.assertIn("position: sticky", rule)
        self.assertIn("top: var(--tabs-h)", rule)

    def test_the_card_blocker_clamps_to_two_lines(self):
        self.assertIn("-webkit-line-clamp: 2", self._rule(".ro-blocker"))

    def test_desktop_table_scrolls_horizontally_and_keeps_ilvl_unwrapped(self):
        self.assertIn("overflow-x: auto", self._rule(".ro-table"))
        self.assertIn(
            "white-space: nowrap", self._rule(".ro-table .table td:nth-child(7)")
        )
        self.assertNotIn(".ro-table .table td:nth-child(6)", self.CSS)


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheDesktopZoneAndUnsharedBlockers(unittest.TestCase):
    """The desktop table shows Zone after Guild (with notMeasured() fallback),
    grouped stuck mode only hides per-row blockers when a named family states a
    shared blocker, and pageLine() does not claim a member waited longest when
    no stuck member has a measured since timestamp."""

    MIXED_ROSTER = {
        "checked_at": 100000,
        "basis": "",
        "families": {"Grug": ["Grug", "Bork"], "Zug": ["Zug", "Zork"]},
        "stalled_families": [
            {
                "leader": "Grug",
                "members": ["Grug", "Bork"],
                "since": 96820,
                "blocker": SHARED_GRUG,
            }
        ],
        "members": [
            member(
                "Grug",
                60,
                "Warrior",
                "Cave",
                "Stormwind",
                family="Grug",
                lead=True,
                stuck=True,
                since=96820,
                blocker=SHARED_GRUG,
                step="Idle at Trade District",
            ),
            member(
                "Bork",
                60,
                "Rogue",
                "Cave",
                "Stormwind",
                family="Grug",
                stuck=True,
                since=96820,
                blocker=SHARED_GRUG,
                step="Waiting at mailbox",
            ),
            member(
                "Zug",
                60,
                "Warrior",
                "Bonkers",
                "Silverpine Forest",
                family="Zug",
                lead=True,
                stuck=True,
                since=82000,
                blocker="town errand, no vendor within reach",
                step="Selling grey loot",
            ),
            member(
                "Zork",
                60,
                "Druid",
                "Bonkers",
                "",
                family="Zug",
                stuck=True,
                since=95680,
                blocker="waiting on quest turn-in",
                step="Pathing to Sepulcher",
            ),
            member(
                "Loner",
                39,
                "Shaman",
                "Hollow",
                "The Barrens",
                family="",
                stuck=True,
                since=97480,
                blocker="bags full, no vendor in zone",
                step="Walking to Crossroads",
            ),
            member(
                "Drifter",
                41,
                "Hunter",
                "Hollow",
                None,
                family="",
                stuck=False,
                step="Questing",
            ),
        ],
    }

    def _render_roster(self, roster, start="#/members"):
        reads = {"/api/v2/roster": roster, "/api/guildgear": GUILDGEAR}
        script = (
            "const c = ctx(undefined, %s);\nconsole.log(JSON.stringify(V.render(c).s));"
        ) % (json.dumps(reads),)
        return run(start, script)

    def _row_of(self, table_part, name):
        for chunk in table_part.split("<tr>"):
            if ('href="#/m/' + name + '"') in chunk:
                return chunk.split("</tr>", 1)[0]
        raise AssertionError("no table row for " + name)

    def test_desktop_table_renders_zone_column_after_guild_with_unmeasured_fallback(
        self,
    ):
        out = self._render_roster(self.MIXED_ROSTER, "#/members")
        _, table_part = region(out).split('<div class="card ro-table">', 1)
        thead = table_part.split("<thead>", 1)[1].split("</thead>", 1)[0]
        self.assertIn('<th scope="col">Guild</th><th scope="col">Zone</th>', thead)

        grug_row = self._row_of(table_part, "Grug")
        self.assertIn("<td>Cave</td><td>Stormwind</td>", grug_row)

        zork_row = self._row_of(table_part, "Zork")
        self.assertIn(
            '<td>Bonkers</td><td><span class="unmeasured">not measured</span></td>',
            zork_row,
        )

        drifter_row = self._row_of(table_part, "Drifter")
        self.assertIn(
            '<td>Hollow</td><td><span class="unmeasured">not measured</span></td>',
            drifter_row,
        )

    def test_grouped_stuck_view_shows_blockers_for_mixed_family_and_solo_members(self):
        out = self._render_roster(self.MIXED_ROSTER, "#/members?stuck=1")
        cards_part, table_part = region(out).split('<div class="card ro-table">', 1)

        # Named stalled family states its shared blocker once and hides per-row blockers.
        self.assertEqual(1, cards_part.count("Shared blocker, stated once: "))
        self.assertEqual(1, table_part.count("Shared blocker, stated once: "))
        self.assertIn('colspan="11"', table_part)
        self.assertNotIn('class="muted ro-blocker"', card_of(cards_part, "Grug"))
        self.assertNotIn('class="muted ro-blocker"', card_of(cards_part, "Bork"))
        self.assertIn('<td class="muted"></td>', self._row_of(table_part, "Grug"))
        self.assertIn('<td class="muted"></td>', self._row_of(table_part, "Bork"))

        # Mixed-blocker family has no shared blocker header and shows each member's blocker.
        self.assertIn("Zug&#39;s family", cards_part)
        self.assertIn("Zug&#39;s family", table_part)
        self.assertIn(
            '<span class="muted ro-blocker">town errand, no vendor within reach</span>',
            card_of(cards_part, "Zug"),
        )
        self.assertIn(
            '<span class="muted ro-blocker">waiting on quest turn-in</span>',
            card_of(cards_part, "Zork"),
        )
        self.assertIn(
            '<td class="muted">town errand, no vendor within reach</td>',
            self._row_of(table_part, "Zug"),
        )
        self.assertIn(
            '<td class="muted">waiting on quest turn-in</td>',
            self._row_of(table_part, "Zork"),
        )

        # Solo stuck member under "Not in a family" never lifts a shared blocker.
        self.assertIn("Not in a family", cards_part)
        self.assertIn("Not in a family", table_part)
        self.assertIn(
            '<span class="muted ro-blocker">bags full, no vendor in zone</span>',
            card_of(cards_part, "Loner"),
        )
        self.assertIn(
            '<td class="muted">bags full, no vendor in zone</td>',
            self._row_of(table_part, "Loner"),
        )

    def test_unmeasured_wait_times_do_not_claim_a_member_waited_longest(self):
        unmeasured_roster = {
            "checked_at": 100000,
            "basis": "",
            "families": {},
            "stalled_families": [],
            "members": [
                member(
                    "Grug",
                    38,
                    "Warrior",
                    "Cave",
                    "Stranglethorn Vale",
                    stuck=True,
                    since=None,
                    blocker="Died 6 times in 18m",
                ),
                member(
                    "Vex",
                    40,
                    "Mage",
                    "Cave",
                    "Scarlet Monastery",
                    stuck=True,
                    since=None,
                    blocker="4 wipes in 22m",
                ),
            ],
        }
        out = self._render_roster(unmeasured_roster, "#/members")
        self.assertIn("2 members are stuck. Wait time is not measured.", out)
        self.assertNotIn("Grug has waited longest", out)
        self.assertNotIn("has waited longest", out)


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheDualStateBadges(unittest.TestCase):
    """Dead-and-stuck and ghost-and-stuck members show both stuck duration and
    their Dead/Ghost tag across cards, desktop rows, profile headers and gear
    views, while staying counted and matched by the Ghosts chip."""

    DUAL_ROSTER = {
        "checked_at": 100000,
        "basis": "",
        "families": {},
        "stalled_families": [],
        "members": [
            member(
                "Grug",
                38,
                "Warrior",
                "Cave",
                "Stranglethorn Vale",
                stuck=True,
                since=94600,
                blocker="Died 6 times in 18m",
                step="Dying in Stranglethorn Vale",
                life="dead",
                online=True,
            ),
            member(
                "Vex",
                40,
                "Death Knight",
                "Cave",
                "Scarlet Monastery",
                stuck=True,
                since=None,
                blocker="4 wipes in 22m on Herod",
                step="Run wipe in Scarlet Monastery",
                life="ghost",
                online=True,
            ),
            member(
                "Bork",
                35,
                "Warrior",
                "Bonkers",
                "Arathi Highlands",
                stuck=True,
                since=98500,
                blocker="Trainer refused spell",
                step="Waiting on class quest",
                life="alive",
                online=True,
            ),
            member(
                "Ugga",
                36,
                "Priest",
                "Bonkers",
                "Desolace",
                stuck=False,
                life="ghost",
                online=True,
                step="Running back to corpse",
            ),
        ],
    }

    DUAL_GEAR = {
        "empty_warn": 6,
        "empty_warn_level": 20,
        "slots": 17,
        "guilds": [
            {
                "name": "Cave",
                "members": [
                    gear("Grug", 38, "Warrior", "Cave", 34, 17, 0, True, None, []),
                    gear("Vex", 40, "Death Knight", "Cave", 38, 17, 0, True, None, []),
                ],
            },
            {
                "name": "Bonkers",
                "members": [
                    gear("Bork", 35, "Warrior", "Bonkers", 30, 17, 0, True, None, []),
                    gear("Ugga", 36, "Priest", "Bonkers", 32, 17, 0, True, None, []),
                ],
            },
        ],
    }

    def _render_dual(self, start="#/members"):
        reads = {"/api/v2/roster": self.DUAL_ROSTER, "/api/guildgear": self.DUAL_GEAR}
        script = (
            "const c = ctx(undefined, %s);\nconsole.log(JSON.stringify(V.render(c).s));"
        ) % (json.dumps(reads),)
        return run(start, script)

    def test_cards_and_table_rows_render_dual_state_badges(self):
        out = self._render_dual()
        cards_part, table_part = region(out).split('<div class="card ro-table">', 1)

        grug_card = card_of(cards_part, "Grug")
        self.assertIn('class="state-pair"', grug_card)
        self.assertIn("Stuck 1h 30m", grug_card)
        self.assertIn('class="tag tag-bad state-life">Dead</span>', grug_card)

        vex_card = card_of(cards_part, "Vex")
        self.assertIn('class="state-pair"', vex_card)
        self.assertIn("Stuck, since not measured", vex_card)
        self.assertIn('class="tag tag-bad state-life">Ghost</span>', vex_card)

        bork_card = card_of(cards_part, "Bork")
        self.assertIn("Stuck 25m", bork_card)
        self.assertNotIn("state-pair", bork_card)
        self.assertNotIn("state-life", bork_card)

        ugga_card = card_of(cards_part, "Ugga")
        self.assertIn("Ghost", ugga_card)
        self.assertNotIn("Stuck", ugga_card)

        # Desktop table tail matches mobile cards for dead/ghost stuck members.
        self.assertIn(
            '<span class="state-pair"><span class="warn">1h 30m</span><span class="tag tag-bad state-life">Dead</span></span>',
            table_part,
        )
        self.assertIn(
            '<span class="state-pair"><span class="dim">since not measured</span><span class="tag tag-bad state-life">Ghost</span></span>',
            table_part,
        )

    def test_ghosts_chip_and_count_include_dead_and_ghost_stuck_members(self):
        out = self._render_dual("#/members?ghost=1")
        # 3 dead/ghost total: Grug (dead+stuck), Vex (ghost+stuck), Ugga (ghost)
        self.assertIn("<b>3</b> dead or ghost", out)
        body = region(out)
        self.assertIn('href="#/m/Grug"', body)
        self.assertIn('href="#/m/Vex"', body)
        self.assertIn('href="#/m/Ugga"', body)
        self.assertNotIn('href="#/m/Bork"', body)

    def test_profile_header_and_gear_table_render_dual_state(self):
        reads = {"/api/v2/roster": self.DUAL_ROSTER, "/api/guildgear": self.DUAL_GEAR}
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp) / "app"
            shutil.copytree(APP, root)
            (root / "package.json").write_text('{"type": "module"}', encoding="utf-8")
            code = (
                "const START = '#/m/Grug';\n%s\n"
                "const Member = (await import(%s)).default;\n"
                "const Gear = (await import(%s)).default;\n"
                "const reads = %s;\n"
                "const mc = {view: 'member', section: 'members', params: {name: 'Grug'}, query: {}, hash: '#/m/Grug', isPhone: false,"
                " get: (p) => (p in reads ? {data: reads[p], at: 1, error: null} : {data: undefined, at: 0, error: null, loading: true})};\n"
                "const gc = {view: 'gear', section: 'members', params: {tab: 'table'}, query: {}, hash: '#/members/gear/table', isPhone: false,"
                " get: (p) => (p in reads ? {data: reads[p], at: 1, error: null} : {data: undefined, at: 0, error: null, loading: true})};\n"
                "console.log(JSON.stringify({member: Member.render(mc).s, gear: Gear.render(gc).s}));"
            ) % (
                PAGE,
                json.dumps((root / "views" / "member.js").as_uri()),
                json.dumps((root / "views" / "gear.js").as_uri()),
                json.dumps(reads),
            )
            proc = subprocess.run(
                [shutil.which("node"), "--input-type=module", "-e", code],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        if proc.returncode != 0:
            raise AssertionError(proc.stderr)
        got = json.loads(proc.stdout)
        self.assertIn('class="state-pair"', got["member"])
        self.assertIn("Stuck 1h 30m", got["member"])
        self.assertIn('class="tag tag-bad state-life">Dead</span>', got["member"])
        self.assertIn('class="state-pair"', got["gear"])
        self.assertIn("Stuck 1h 30m", got["gear"])
        self.assertIn('class="tag tag-bad state-life">Dead</span>', got["gear"])

    def test_members_view_renders_structured_page_head_tones_and_fallbacks(self):
        stuck_html = render("#/members")
        self.assertIn('<header class="page-head">', stuck_html)
        self.assertIn('<span class="page-head-aside">', stuck_html)
        self.assertIn('<p class="summary summary-warn" data-tone="warn">', stuck_html)
        clean_roster = {
            "checked_at": 90000,
            "stalled_families": [],
            "members": [
                member("Grug", 60, "Warrior", "Cave", "Elwynn Forest", step="Questing"),
            ],
        }
        clean_html = run(
            "#/members",
            "const c = ctx('roster', %s);\nconsole.log(JSON.stringify(V.render(c).s));"
            % json.dumps({"/api/v2/roster": clean_roster, "/api/guildgear": GUILDGEAR}),
        )
        self.assertIn(
            '<p class="summary summary-ok" data-tone="ok">Nobody is stuck right now.</p>',
            clean_html,
        )
        loading_html = run(
            "#/members",
            "console.log(JSON.stringify(V.render(ctx('roster', {})).s));",
        )
        self.assertIn('<p class="summary">Reading roster status...</p>', loading_html)
        failed_html = run(
            "#/members",
            "const c = {view: 'members', section: 'members', params: {}, query: {}, hash: '#/members', isPhone: false,\n"
            "  get: () => ({data: undefined, at: 0, error: new Error('HTTP 503')})};\n"
            "console.log(JSON.stringify(V.render(c).s));",
        )
        self.assertIn(
            '<p class="summary summary-bad" data-tone="bad">Roster status is <span class="unmeasured">not measured</span>: the world did not answer.</p>',
            failed_html,
        )


if __name__ == "__main__":
    unittest.main()
