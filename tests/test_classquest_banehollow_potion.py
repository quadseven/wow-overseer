"""Lord Banehollow (7623) hand-in via Shadowy Potion (18802 / spell 23179) (#4431).

Measured on the dev realm on 2026-12-30: 17 warlocks (including approved raid
seats Fuggo, Haggo, and Grumpzug) held Lord Banehollow (7623) complete.
Lord Banehollow (entry 9516, map 1 at 5431,-424 in Shadow Hold) has faction
1434 (hostile to both Alliance and Horde), so classquest.own_side rightly
refused to send an undisguised member to him. In-game a player buys one
Shadowy Potion (item 18802, 6 gold) from Gorzeeki Wildeyes (14437, map 0),
walks to the mouth of Shadow Hold, drinks it (Taint of Shadow, spell 23179,
20 minutes), hands in 7623, and takes 7624 while the disguise lasts.
"""

import unittest
from unittest import mock

import classquest
import guildjobs
from test_classquest import (
    EASTERN,
    KALIMDOR,
    class_plan,
    class_steps,
    qrow,
    who,
)

WARLOCK = 9
WARLOCK_SORT = -61
BOTH_HOSTILE = 6  # FactionTemplate EnemyGroup hostile to both Alliance & Horde

BANEHOLLOW = {
    "guid": 95160,
    "entry": 9516,
    "map_id": KALIMDOR,
    "x": 5431.0,
    "y": -424.0,
    "name": "Lord Banehollow",
    "enemy_group": BOTH_HOSTILE,
}
TREY_LIGHTFORGE = {
    "guid": 39094,
    "entry": 11020,
    "map_id": KALIMDOR,
    "x": 5201.0,
    "y": -572.0,
    "z": 289.0,
    "name": "Remains of Trey Lightforge",
    "enemy_group": 0,
}
NIBY = {
    "guid": 95280,
    "entry": 14469,
    "map_id": KALIMDOR,
    "x": 5414.0,
    "y": -738.0,
    "z": 345.0,
    "name": "Niby the Almighty",
    "enemy_group": 0,
}
GORZEEKI = {
    "guid": 144370,
    "entry": 14437,
    "map_id": EASTERN,
    "x": -7649.0,
    "y": -631.0,
    "name": "Gorzeeki Wildeyes",
    "enemy_group": 0,
}


def banehollow_book(banehollow_safe=None):
    if banehollow_safe is None:
        banehollow_safe = (TREY_LIGHTFORGE, NIBY)
    late = [
        qrow(
            7623,
            "Lord Banehollow",
            sort=WARLOCK_SORT,
            min_level=60,
            reward=0,
        ),
        qrow(
            7624,
            "Ulathek the Traitor",
            sort=WARLOCK_SORT,
            min_level=60,
            prev=7623,
            reward=0,
            item1=18719,
            item_count1=1,
        ),
    ]
    giver_rows = [
        {"quest": 7623, "role": "start", **GORZEEKI},
        {"quest": 7623, "role": "end", **BANEHOLLOW},
        {"quest": 7624, "role": "start", **BANEHOLLOW},
        {"quest": 7624, "role": "end", **BANEHOLLOW},
    ]
    return classquest.build(
        quest_rows=[],
        giver_rows=giver_rows,
        spawn_rows=[],
        loot_rows=[],
        late_rows=late,
        banehollow_safe=banehollow_safe,
    )


def warlock(name="Haggo", map_id=EASTERN, money=850000, carried=(), **over):
    base = dict(
        guild="Cave",
        role=guildjobs.RAIDER,
        class_id=WARLOCK,
        level=60,
        map_id=map_id,
        x=-7000.0 if map_id == EASTERN else 4000.0,
        y=-500.0,
        money=money,
        free_slots=4,
        carried=carried,
        quest_log={7623: classquest.STATUS_COMPLETE},
        quests_done=frozenset(),
    )
    base.update(over)
    return who(name, **base)


def carried_potion(count=1):
    return (guildjobs.Carried(guid=99001, entry=18802, count=count),)


def recent_row(name, command, age, status="delivered", action=classquest.ACTION):
    return guildjobs.Recent(
        name=name,
        action=action,
        age_minutes=age,
        status=status,
        command=command,
    )


class HandinGateRequiresAura(unittest.TestCase):
    """classquest.handins stays shut for 7623 without aura 23179 and opens with it."""

    def test_handins_stays_shut_without_taint_of_shadow_aura(self):
        # Expected (lead 2026-12-30): without aura 23179, own_side filters
        # Lord Banehollow (faction 1434, hostile to both sides), so handins
        # returns BLOCKED rather than exploiting the module gap.
        b = banehollow_book()
        m = warlock(map_id=KALIMDOR)
        moves = classquest.handins(b, m)
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0].kind, classquest.BLOCKED)

    def test_handins_opens_with_taint_of_shadow_aura(self):
        # Expected (lead 2026-12-30): with aura 23179 active, handins emits
        # TURN_IN for 7623 at Lord Banehollow, and class_plan appends take 7624.
        b = banehollow_book()
        m = warlock(map_id=KALIMDOR, auras=frozenset({23179}))
        moves = classquest.handins(b, m)
        self.assertEqual(len(moves), 1)
        self.assertEqual(moves[0].kind, classquest.TURN_IN)
        self.assertEqual(moves[0].spot.guid, BANEHOLLOW["guid"])
        result = class_plan([m], b=b)
        steps = class_steps(result)
        self.assertEqual(len(steps), 1)
        self.assertIn(
            "walk-to-spawn creature:%d" % BANEHOLLOW["guid"],
            steps[0].walk.command,
        )
        self.assertEqual(
            [r.command for r in steps[0].rows],
            ["turnin quest:7623", "take quest:7624"],
        )


class ShadowyPotionTrip(unittest.TestCase):
    """Buy one at Gorzeeki, cross to Felwood, drink at Niby, turn in 7623, take 7624."""

    def setUp(self):
        patcher = mock.patch.dict("os.environ", {"OVERSEER_FAST_WALK": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_safe_spot_pins_niby_14469_over_nearer_trey_11020(self):
        # Expected (lead 2026-12-30): Remains of Trey Lightforge (11020) is
        # faction 35 and nearer to 9516, but lies deep inside Shadow Hold.
        # Only Niby the Almighty (14469) is accepted; when 14469 is missing,
        # banehollow_safe is None and no trip is planned.
        b = banehollow_book(banehollow_safe=(TREY_LIGHTFORGE, NIBY))
        self.assertEqual(b.banehollow_safe.entry, 14469)
        self.assertEqual(b.banehollow_safe.guid, NIBY["guid"])
        b_missing = banehollow_book(banehollow_safe=(TREY_LIGHTFORGE,))
        self.assertIsNone(b_missing.banehollow_safe)
        m = warlock(map_id=KALIMDOR, carried=carried_potion(1))
        self.assertEqual(class_steps(class_plan([m], b=b_missing)), [])

    def test_waits_when_module_walk_speed_not_yet_mended(self):
        # Expected (lead 2026-12-30): without OVERSEER_FAST_WALK enabled,
        # nobody spends 6 gold or starts a 17-19m walk inside a 20m aura.
        b = banehollow_book()
        m = warlock(map_id=EASTERN, money=850000)
        with mock.patch.dict("os.environ", {"OVERSEER_FAST_WALK": ""}):
            self.assertEqual(class_steps(class_plan([m], b=b)), [])
            step, _doing, note = guildjobs.class_step(m, b, (), 20000.0)
            self.assertIsNone(step)
            self.assertIn("walk speed", note)

    def test_buys_one_potion_at_gorzeeki_on_map_0_when_none_carried(self):
        # Expected (lead 2026-12-30): member on map 0 with 7623 complete, 0
        # potions, and >= 6 gold buys exactly 1 Shadowy Potion (18802).
        b = banehollow_book()
        result = class_plan([warlock(map_id=EASTERN, money=850000)], b=b)
        steps = class_steps(result)
        self.assertEqual(len(steps), 1)
        self.assertIn("walk-to-vendor item:18802", steps[0].walk.command)
        self.assertEqual(len(steps[0].rows), 1)
        self.assertEqual(steps[0].rows[0].kind, "buy")
        self.assertTrue(steps[0].rows[0].command.startswith("entry:18802 count:1 "))

    def test_waits_for_own_coin_when_under_6_gold(self):
        # Expected (lead 2026-12-30): Snarg/Fuggo/Mok/Grumbles with < 6 gold
        # wait for their own coin; no buy step is emitted.
        b = banehollow_book()
        m = warlock("Fuggo", map_id=EASTERN, money=20000)
        result = class_plan([m], b=b)
        self.assertEqual(class_steps(result), [])
        step, _doing, note = guildjobs.class_step(m, b, (), 20000.0)
        self.assertIsNone(step)
        self.assertIn("Shadowy Potion", note)
        self.assertIn("6 gold", note)

    def test_crosses_to_map_0_to_buy_potion_when_on_map_1_with_coin(self):
        b = banehollow_book()
        result = class_plan([warlock(map_id=KALIMDOR, money=850000)], b=b)
        steps = class_steps(result)
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0].rows[0].command, "cross-to-map map:0")

    def test_crosses_to_map_1_when_carrying_potion_on_map_0(self):
        # Expected (lead 2026-12-30): never drinks the 20m potion on map 0;
        # crosses to Kalimdor first.
        b = banehollow_book()
        m = warlock(map_id=EASTERN, carried=carried_potion(1))
        result = class_plan([m], b=b)
        steps = class_steps(result)
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0].rows[0].command, "cross-to-map map:1")

    def test_on_map_1_with_potion_drinks_at_safe_spot_hands_in_7623_takes_7624(self):
        # Expected (lead 2026-12-30): walk to mouth of Shadow Hold (safe spot),
        # drink 18802, walk to Lord Banehollow, turnin 7623, take 7624 in one trip.
        b = banehollow_book()
        m = warlock(map_id=KALIMDOR, carried=carried_potion(1))
        result = class_plan([m], b=b)
        steps = class_steps(result)
        self.assertEqual(len(steps), 1)
        self.assertIn(
            "walk-to-spawn creature:%d" % NIBY["guid"],
            steps[0].walk.command,
        )
        cmds = [r.command for r in steps[0].rows]
        self.assertEqual(cmds[0], "use-item-here item:18802")
        self.assertIn("walk-to-spawn creature:%d" % BANEHOLLOW["guid"], cmds[1])
        self.assertEqual(cmds[2], "turnin quest:7623")
        self.assertEqual(cmds[3], "take quest:7624")

    def test_second_potion_waits_for_aura_expiry_and_caps_at_two_per_day(self):
        # Expected (lead 2026-12-30): a second potion is allowed only after
        # the 20m aura ran out, and at most 2 per member per day.
        b = banehollow_book()
        m = warlock(map_id=EASTERN, money=850000)
        # Drunk 10m ago (aura still within 20m window): do NOT buy a second.
        recent_fresh = (recent_row("Haggo", "use-item-here item:18802", 10),)
        self.assertEqual(class_steps(class_plan([m], b=b, recent=recent_fresh)), [])
        # Bought and drunk 30m ago (aura expired): allowed to buy 2nd potion.
        recent_expired = (
            recent_row("Haggo", "entry:18802 count:1 max:66000", 40),
            recent_row("Haggo", "use-item-here item:18802", 30),
        )
        steps = class_steps(class_plan([m], b=b, recent=recent_expired))
        self.assertEqual(len(steps), 1)
        self.assertTrue(steps[0].rows[0].command.startswith("entry:18802 count:1 "))
        # Two potions already bought today: capped at 2 per day.
        recent_capped = (
            recent_row("Haggo", "entry:18802 count:1 max:66000", 40),
            recent_row("Haggo", "entry:18802 count:1 max:66000", 120),
        )
        self.assertEqual(class_steps(class_plan([m], b=b, recent=recent_capped)), [])

    def test_7624_in_book_late_is_never_hunted_alone(self):
        # Expected (lead 2026-12-30): nobody is sent into 7624 (Ulathek 14523)
        # alone; Book.late quests are never hunted by classquest.moves.
        b = banehollow_book()
        m = warlock(
            map_id=KALIMDOR,
            quest_log={7624: 3},
            quests_done=frozenset({7623}),
        )
        self.assertEqual(classquest.moves(b, m), [])

    def test_approved_raid_seats_go_first_before_unassigned_warlocks(self):
        # Expected (lead 2026-12-30): approved raid seats (Haggo) go before
        # unassigned warlocks (Thog) under class_candidates.
        b = banehollow_book()
        haggo = warlock("Haggo", map_id=EASTERN, role=guildjobs.RAIDER)
        thog = warlock("Thog", map_id=EASTERN, role=guildjobs.UNASSIGNED)
        result = class_plan([haggo], b=b, class_candidates=[thog])
        holders = [s.holder for s in class_steps(result)]
        self.assertEqual(holders, ["Haggo", "Thog"])


if __name__ == "__main__":
    unittest.main()
