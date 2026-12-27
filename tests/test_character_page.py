"""The Character page (app/views/_character.js): the profile's gear tab.

Named slots around the turntable, the stats, the Molten Core card, the live
run with its party, and the family when the member is in no run. What was not
read says so: an unread run is never "Not in a run", an unread slot is never
"empty". Now's panel keeps the compact card, which reads nothing more.
"""

import json
import shutil
import unittest

from test_member_detail_3372 import member, render

ARMORY = "/api/armory/member?name=Grug"
NOW = "/api/v3/now"


def slot(name, entry, **more):
    return {
        "slot": name,
        "empty": False,
        "cosmetic": False,
        "entry": entry,
        "name": "Item %d" % entry,
        "quality": 3,
        "item_level": 58,
        **more,
    }


def armory(slots, origin=None, stats=()):
    return {
        "member": {
            "present": True,
            "name": "Grug",
            "level": 60,
            "class": "Warrior",
            "guild": "Cave",
            "portrait": {},
            "gear": {"average_item_level": 58, "worn": len(slots), "slots": 17},
            "slots": slots,
            "stats": {"rows": list(stats), "gloss": ""},
            "spec": None,
        },
        "doll": {
            "left": ["head", "shirt", "main hand"],
            "right": ["hands", "off hand", "ranged"],
        },
        "origin": origin or {},
    }


def run(**more):
    return {
        "id": 7,
        "place": "Dire Maul",
        "live": True,
        "party": [
            {"name": "Grug", "seat": "tank", "class": "warrior", "level": 60},
            {"name": "Ugga", "seat": "healer", "class": "priest", "level": 59},
        ],
        "bosses_done": 2,
        "bosses_total": 5,
        "deaths": 1,
        "seconds_inside": 1130,
        **more,
    }


def page(reads, panel=False):
    kin = dict(member(), name="Og", zone="Stormwind")
    roster = {"members": [member(), kin], "checked_at": 1_800_000_000, "basis": ""}
    reads = {"/api/v2/roster": roster, **reads}
    draw = "M.gearTab(c, {name: 'Grug'})" if panel else "M.default.render(c)"
    return render(
        "views/member.js",
        "const reads = %s;\n" % json.dumps(reads)
        + "const c = ctx('member', {name: 'Grug', tab: 'gear'}, reads);\n"
        + "console.log(JSON.stringify({page: String(%s), reads: M.default.reads(c)}));"
        % draw,
        hash_="#/m/Grug/gear",
    )


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class TheCharacterPage(unittest.TestCase):
    def test_each_worn_slot_is_named_once_and_weapons_sit_below(self):
        slots = [slot(s, i) for i, s in enumerate(("head", "main hand", "hands"), 1)]
        slots.append(slot("shirt", 9, cosmetic=True))
        out = page({ARMORY: armory(slots)})["page"]
        body, arms = out.split('<div class="ch-arms">')
        for entry in (1, 3):
            self.assertEqual(body.count('<span class="ch-item">Item %d<' % entry), 1)
        self.assertNotIn("Item 2<", body)
        self.assertEqual(arms.count('<span class="ch-item">Item 2<'), 1)
        self.assertNotIn("Item 9<", out)

    def test_an_empty_slot_and_an_unread_one_read_apart(self):
        empty = {"slot": "head", "empty": True, "empty_kind": "missing"}
        out = page({ARMORY: armory([empty])})["page"]
        self.assertIn('class="ch-slot empty missing"', out)
        self.assertIn('<span class="ch-item">empty</span>', out)
        hands = out.split('<span class="ch-kind">Hands</span>')[1]
        self.assertTrue(
            hands.startswith(
                '<span class="ch-item"><span class="unmeasured">not measured'
            )
        )

    def test_the_live_run_and_its_party(self):
        runs = {"data": {"runs": [run(id=6, live=False, place="Old run"), run()]}}
        out = page({ARMORY: armory([]), NOW: runs})["page"]
        self.assertIn('href="#/runs/7">Dire Maul</a>', out)
        self.assertNotIn("Old run", out)
        self.assertIn("2 of 5 bosses", out)
        self.assertIn("18m inside | 1 death<", out)
        self.assertIn("L59 Healer", out)
        self.assertNotIn("Grug&#39;s family", out)

    def test_in_no_run_the_family_is_shown(self):
        out = page({ARMORY: armory([]), NOW: {"data": {"runs": []}}})["page"]
        self.assertIn("Not in a run.", out)
        self.assertIn("s family</h2>", out)
        self.assertIn("Stormwind", out)

    def test_runs_that_were_not_read_are_not_no_run(self):
        out = page({ARMORY: armory([])})["page"]
        self.assertNotIn("Not in a run.", out)
        self.assertIn('Current run</h2></div><span class="unmeasured">', out)

    def test_unmeasured_run_numbers_say_so(self):
        runs = {"data": {"runs": [run(bosses_total=None, seconds_inside=None)]}}
        out = page({ARMORY: armory([]), NOW: runs})["page"]
        self.assertIn("bosses not measured", out)
        self.assertNotIn("0m inside", out)

    def test_origins_and_sets_come_from_the_read(self):
        worn = {"name": "Valor", "worn": 1, "total": 8}
        worn["pieces"] = [
            {"name": "Helm of Valor", "worn": True},
            {"name": "Boots of Valor", "worn": False},
        ]
        slots = [slot("head", 1, tooltip={"set": worn}), slot("hands", 2)]
        origin = {
            "1": {"known": True, "line": "Won on a need roll"},
            "2": {"known": False, "line": "Origin not recorded"},
        }
        out = page({ARMORY: armory(slots, origin)})["page"]
        self.assertIn("Won on a need roll", out)
        self.assertNotIn("Origin not recorded", out)
        self.assertIn("1 of 8", out)
        self.assertIn("Helm of Valor", out)
        self.assertNotIn("Boots of Valor", out)

    def test_only_the_page_reads_the_runs(self):
        reads = {ARMORY: armory([slot("head", 1)])}
        self.assertIn(NOW, page(reads)["reads"])
        panel = page(reads, panel=True)["page"]
        self.assertIn('class="pd-doll"', panel)
        self.assertNotIn("Current run", panel)


if __name__ == "__main__":
    unittest.main()
