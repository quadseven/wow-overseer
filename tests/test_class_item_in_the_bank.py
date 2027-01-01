"""An item an open class quest needs comes out of the bank before the work (#1447).

A Fire Sapta may be owned once. With one in the bank, the repeatable quest that
hands out another (1464) is refused for ever, and Call of Fire (1526), which needs
it drunk, never starts. No column of 1526 names the sapta, so the item plan had
banked it. Names here are invented; the quests and items are the world's.
"""

import unittest
from dataclasses import replace
from unittest import mock

import classquest
import guildjobs
import itemplan_data
from test_call_of_fire_1526 import (
    KALIMDOR,
    MANIFESTATION,
    SHAMAN,
    TELF_JOOLAM,
    call_of_fire_book,
)
from test_classquest import class_plan, class_steps, qrow, who
from test_classquest_use import carried, taming
from test_classquest_use import who as hunter
from test_guildsocial_bridge import bridge

SAPTA, TORCH = 6636, 6653
FIRE, REFILL, TAMING = 1526, 1464, 6062
DONE, OPEN = classquest.STATUS_COMPLETE, classquest.STATUS_INCOMPLETE
BANKER = classquest.Spawn(
    222, 0, KALIMDOR, -300.0, -4000.0, "Clerk", near=6, creature=True
)


def fire_book():
    """Call of Fire with the repeatable quest that refills its sapta."""
    book = call_of_fire_book()
    refill = classquest.build(
        quest_rows=[qrow(REFILL, "Fire Sapta", sort=-82, min_level=10, reward=0)],
        giver_rows=[
            {"quest": REFILL, "role": role, **TELF_JOOLAM} for role in ("start", "end")
        ],
        loot_rows=[],
        spawn_rows=[],
    )
    return replace(book, quests={**book.quests, **refill.quests})


def shaman(log, **kw):
    facts = dict(
        level=60,
        class_id=SHAMAN,
        race=6,
        map_id=KALIMDOR,
        x=MANIFESTATION["x"] + 900,
        y=MANIFESTATION["y"],
        alive=True,
        free_slots=8,
        quest_log=log,
        carried=carried((TORCH, 1)),
    )
    return who("Horn", **{**facts, **kw})


def commands(m, book):
    steps = class_steps(class_plan([m], book))
    return [r.command for s in steps for r in s.rows]


class TheBankComesFirst(unittest.TestCase):
    def visit(self, quest, guid=9, **kw):
        return dict(quest_withdrawals={quest: (guid,)}, quest_banker=BANKER, **kw)

    def test_a_hunt_waits_for_the_item_in_the_bank(self):
        m = shaman({FIRE: OPEN}, **self.visit(FIRE))
        self.assertEqual(["withdraw guid:9"], commands(m, fire_book()))

    def test_with_no_banker_in_reach_the_hunt_goes_on_as_before(self):
        plain = commands(shaman({FIRE: OPEN}), fire_book())
        m = shaman({FIRE: OPEN}, quest_withdrawals={FIRE: (9,)})
        self.assertEqual(plain, commands(m, fire_book()))
        self.assertTrue(plain)

    def step(self, m, cap=20_000, recent=()):
        step, _doing, _note = guildjobs.class_step(m, fire_book(), recent, cap)
        return step and [r.command for r in step.rows]

    def test_a_banker_past_the_pass_s_reach_does_not_stop_the_hunt(self):
        far = replace(BANKER, x=MANIFESTATION["x"] + 900 + 2600, y=MANIFESTATION["y"])
        plain = self.step(shaman({FIRE: OPEN}), cap=1500)
        m = shaman({FIRE: OPEN}, **self.visit(FIRE))
        m = replace(m, quest_banker=far)
        self.assertEqual(["withdraw guid:9"], self.step(m))
        self.assertTrue(plain)
        self.assertEqual(plain, self.step(m, cap=1500))

    def test_a_deadly_way_to_the_banker_does_not_stop_the_hunt(self):
        m = shaman({FIRE: OPEN}, **self.visit(FIRE))
        m = replace(m, quest_banker=replace(BANKER, x=m.x + 2600, y=m.y))
        plain = self.step(shaman({FIRE: OPEN}))
        with mock.patch.object(
            guildjobs, "deadly_ways", return_value={BANKER.guid: (3, 5)}
        ):
            self.assertEqual(plain, self.step(m))

    def test_a_banked_rod_is_fetched_and_its_quest_not_dropped(self):
        m = hunter(
            level=60, alive=True, free_slots=8, quest_log={TAMING: OPEN}, carried=()
        )
        move, _blocked = classquest.next_move(taming(), m)
        self.assertEqual((classquest.ABANDON, TAMING), (move.kind, move.quest))
        banker = replace(BANKER, map_id=m.map_id, x=m.x, y=m.y)
        m = replace(m, quest_withdrawals={TAMING: (9,)}, quest_banker=banker)
        self.assertEqual(["withdraw guid:9"], commands(m, taming()))

    def test_a_quest_is_not_dropped_while_the_way_to_its_banked_item_is_held(self):
        m = hunter(level=60, alive=True, free_slots=8, quest_log={TAMING: OPEN})
        banker = replace(BANKER, map_id=m.map_id, x=m.x + 2600, y=m.y)
        m = replace(m, quest_withdrawals={TAMING: (9,)}, quest_banker=banker)
        with mock.patch.object(
            guildjobs, "deadly_ways", return_value={BANKER.guid: (3, 5)}
        ):
            self.assertEqual([], commands(m, taming()))


class NoSecondSapta(unittest.TestCase):
    LOG = {REFILL: DONE, FIRE: OPEN}

    def test_one_in_the_bags_is_used_before_another_is_asked_for(self):
        m = shaman(self.LOG, carried=carried((TORCH, 1), (SAPTA, 1)))
        move, _blocked = classquest.next_move(fire_book(), m)
        self.assertEqual((classquest.HUNT, FIRE), (move.kind, move.quest))

    def test_without_one_the_refill_is_handed_in(self):
        move, _blocked = classquest.next_move(fire_book(), shaman(self.LOG))
        self.assertEqual((classquest.TURN_IN, REFILL), (move.kind, move.quest))


class TheBridgeLooksInTheBank(unittest.TestCase):
    def visits(self, log, banked, **kw):
        m = shaman(log, online=True, **kw)
        slots = {"Horn": [(900 + i, entry) for i, entry in enumerate(banked)]}
        rows = [
            dict(name="Horn", guid=g, entry=e, slot=39 + i, bag=0, count=1)
            for i, (g, e) in enumerate(slots["Horn"])
        ]
        facts = {"members": [m]}
        holdings = [
            mock.Mock(template_id=r["entry"], guid=r["guid"], count=1) for r in rows
        ]
        inventory = mock.Mock(carried=(), banked=holdings)
        inventory.name = "Horn"
        with (
            mock.patch.object(bridge, "_fetch_bank_items", return_value=rows),
            mock.patch.object(
                bridge.bank, "members_from_rows", return_value=[inventory]
            ),
            mock.patch.object(bridge, "_fetch_banker_spots", return_value=()),
        ):
            bridge._class_bank_visits(facts, fire_book())
        return facts["members"][0].quest_withdrawals

    def test_the_sapta_is_found_for_the_quest_that_drinks_it_and_the_refill(self):
        got = self.visits({FIRE: OPEN, REFILL: DONE}, [SAPTA])
        self.assertEqual({FIRE: (900,), REFILL: (900,)}, got)

    def test_what_no_open_quest_needs_stays_in_the_bank(self):
        self.assertEqual({}, self.visits({FIRE: OPEN}, [6635]))
        self.assertEqual({}, self.visits({}, [SAPTA]))
        # The refill alone would fetch it, and the plan would bank it again.
        self.assertEqual({}, self.visits({REFILL: DONE}, [SAPTA]))

    def test_the_sapta_is_wanted_only_while_its_quest_is_open(self):
        quest = fire_book().quest(FIRE)
        self.assertEqual(
            {TORCH, 6655, SAPTA}, set(classquest.bank_items(quest, {FIRE: OPEN}))
        )
        self.assertEqual({TORCH, 6655}, set(classquest.bank_items(quest, {FIRE: DONE})))


class ThePlanKeepsTheSapta(unittest.TestCase):
    def needs(self, status):
        log = [{"member": "Horn", "quest": FIRE, "status": status}]
        template = [{"quest": FIRE, "item1": TORCH, "item_count1": 1}]
        return itemplan_data.open_quest_items(log, template)["Horn"]

    def test_an_open_call_of_fire_names_it(self):
        self.assertEqual({TORCH, SAPTA}, set(self.needs(OPEN)))
        self.assertEqual(frozenset(), self.needs(0))


if __name__ == "__main__":
    unittest.main()
