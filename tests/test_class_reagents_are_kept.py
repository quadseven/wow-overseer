"""No route takes the class reagents a member needs out of its bags (#2622).

Read on the dev realm on 2026-12-22: Drogg, a level 60 paladin, bought 5
Symbols of Divinity and 20 Symbols of Kings at 13:14 and again at 17:11 UTC,
and the guild job sold both at 16:16 and at 19:41 (`guildjobs:seat-sell`). The
buyer read the reagents from the member's spells; the item plan had a table of
its own with one entry, the priests' Light Feather, so it sold the rest as
goods that nobody needs.
"""

from __future__ import annotations

import contextlib
import sqlite3
import unittest

import bag_pressure
import classreagents
import itemplan
import itemplan_reads
import itemplan_shadow as shadow
import seatbags

DROGG = "Drogg"
DIVINITY, KINGS, FEATHER = 17033, 21177, 17056
# Divine Intervention, Greater Blessing of Kings, and Levitate.
INTERVENTION, GREATER_KINGS, LEVITATE = 19752, 25898, 1706
SPELLS = {
    INTERVENTION: ((DIVINITY, 1),),
    GREATER_KINGS: ((KINGS, 1),),
    LEVITATE: ((FEATHER, 1),),
}
KNOWN = frozenset({INTERVENTION, GREATER_KINGS})


def row(guid, entry, name, count=1, sell=500, quality=1):
    return {
        "holder": DROGG,
        "item_guid": guid,
        "entry": entry,
        "name": name,
        "quality": quality,
        "count": count,
        "sell_price": sell,
        "item_class": itemplan.C_MISC,
        "bag_family": 0,
        "quest_item": False,
        "reagent": False,
        "profession_needed": False,
    }


def bag():
    return [
        row(1, DIVINITY, "Symbol of Divinity", count=5, sell=500),
        row(2, KINGS, "Symbol of Kings", count=20, sell=37),
        row(3, 100, "Broken Whistle", sell=40),
    ]


def needs(known=KNOWN):
    return {DROGG: classreagents.targets(known, SPELLS)}


def plan(rows, class_reagents, free=2, bank_free=20):
    templates = {
        r["entry"]: {
            "subclass": 0 if r["entry"] == 100 else 1,
            "bonding": 0,
            "req_level": 1,
            "item_level": 1,
            "container_slots": None,
            "fire_res": 0,
            "required_skill_rank": None,
        }
        for r in rows
    }
    extras = shadow.Extras(
        templates=templates,
        instance_soulbound={r["item_guid"]: False for r in rows},
        fire_gear=frozenset(),
        open_quest_items={DROGG: frozenset()},
        bank_free={DROGG: bank_free},
        class_reagents=class_reagents,
    )
    got = seatbags.plan_for([DROGG], "seats", rows, {DROGG: free}, extras)

    def guids(part):
        return {c.guid for c in part.get(DROGG, ())}

    leaving = guids(got.banks) | guids(got.destroys)
    leaving |= {s.candidate.item_guid for s in got.auctions.get(DROGG, ())}
    return guids(got.sales), leaving


class TheSeatsPlanKeepsThem(unittest.TestCase):
    def test_droggs_symbols_stay_and_the_junk_goes(self):
        for free in (2, 0):
            with self.subTest(free=free):
                sold, leaving = plan(bag(), needs(), free=free)
                self.assertEqual({3}, sold)
                self.assertEqual(set(), leaving)

    def test_a_stack_above_what_the_buyer_wants_goes_as_before(self):
        rows = [*bag(), row(4, DIVINITY, "Symbol of Divinity", count=5, sell=500)]
        sold, leaving = plan(rows, needs())
        self.assertEqual(1, len((sold | leaving) & {1, 4}))
        self.assertNotIn(2, sold | leaving)

    def test_a_member_whose_spells_need_none_sells_them(self):
        sold, _leaving = plan(bag(), needs(known=frozenset({LEVITATE})))
        self.assertEqual({1, 2, 3}, sold)

    def test_unread_spells_keep_every_reagent(self):
        sold, leaving = plan(bag(), None)
        self.assertEqual({3}, sold)
        self.assertEqual(set(), leaving)


class OneRuleForTheBuyerAndThePlan(unittest.TestCase):
    def test_the_buyer_wants_nothing_once_the_kept_number_is_carried(self):
        class Member:
            known = KNOWN

            def __init__(self, held):
                self.held = held

            def count(self, entry):
                return self.held.get(entry, 0)

        want = classreagents.targets(KNOWN, SPELLS)
        self.assertEqual({DIVINITY: 5, KINGS: 5}, want)
        self.assertEqual({}, classreagents.wanted(Member(want), SPELLS))
        self.assertEqual(want, classreagents.wanted(Member({}), SPELLS))

    def test_a_warlock_keeps_five_soul_shards(self):
        self.assertEqual({6265: 5}, classreagents.targets({697}, {697: ((6265, 1),)}))


class TheFamilysOwnSaleLeavesThemToThePlan(unittest.TestCase):
    def test_a_symbol_and_an_ankh_are_reagents_and_a_whistle_is_not(self):
        items = {"Ankh": (5, 0), "Symbol of Kings": (15, 1), "Whistle": (15, 0)}
        query = " ".join(
            ("SELECT", bag_pressure.REAGENT_SQL, "FROM (SELECT ? class, ? subclass) it")
        )
        with contextlib.closing(sqlite3.connect(":memory:")) as conn:
            sellable = {
                name
                for name, kind in items.items()
                if not bag_pressure.vendor_refusal(
                    {
                        **row(1, 1, name),
                        "reagent": conn.execute(query, kind).fetchone()[0],
                    }
                )
            }
        self.assertEqual({"Whistle"}, sellable)


class _Cursor:
    def __init__(self, rows):
        self.rows, self.asked = rows, []

    def execute(self, sql, params=()):
        self.asked.append((sql, list(params)))

    def fetchall(self):
        return self.rows


class TheRead(unittest.TestCase):
    def test_every_member_gets_an_answer_and_only_relevant_spells_are_asked(self):
        cur = _Cursor(
            [
                {"member": DROGG, "spell": INTERVENTION},
                {"member": DROGG, "spell": GREATER_KINGS},
            ]
        )
        got = itemplan_reads._class_reagents(cur, [DROGG, "Brug"], lambda _cur: SPELLS)
        self.assertEqual({DROGG: {DIVINITY: 5, KINGS: 5}, "Brug": {}}, got)
        ((_sql, params),) = cur.asked
        self.assertEqual([DROGG, "Brug", *sorted(SPELLS)], params)


if __name__ == "__main__":
    unittest.main()
