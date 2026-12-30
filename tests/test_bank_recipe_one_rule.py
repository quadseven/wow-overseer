"""One rule decides where a banked recipe belongs: the item plan (#4710).

Zug held two copies of one blacksmithing recipe that needs 125. His skill was
36, so the item plan (rule R9) put both in the bank until he can learn it. The
bank pass asked the crafter route first, which had the second copy down for a
guildmate at skill 1, and took it out again. On the dev realm the same stack
went in and out four times on 2026-12-29, and three times on the two days
before. The replay runs both rules themselves, not a copy of their answers.
"""

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import bank  # noqa: E402
import crafters  # noqa: E402
import itemplan  # noqa: E402
import itemplan_shadow as shadow  # noqa: E402
from test_bank import row  # noqa: E402

BLACKSMITHING = 164
ENTRY, SPELL, RANK = 2882, 3330, 125
KEPT, MOVED = 5834042, 11321489
BANK_SLOT, BAG_SLOT = 41, 29
# The four deposits and the four withdrawals the command log holds for
# 2026-12-29, each pair one trip.
TRIPS = (
    (2368364, 2369588),
    (2371316, 2376786),
    (2376829, 2377915),
    (2377976, 2385097),
)


def recipe_row(guid, slot):
    return row(
        holder="Zug",
        level=60,
        item_guid=guid,
        entry=ENTRY,
        name="Plans: Silvered Bronze Shoulders",
        item_class=itemplan.C_RECIPE,
        item_subclass=4,
        quality=2,
        sell_price=500,
        bonding=0,
        required_skill=BLACKSMITHING,
        required_rank=RANK,
        slot=slot,
    )


class Realm:
    """Zug's two copies, his guildmate, and one bank visit at a time."""

    def __init__(self, zug=36, mate=1):
        self.zug, self.mate = zug, mate
        self.slots = {KEPT: BANK_SLOT + 1, MOVED: BAG_SLOT}

    def rows(self, banked):
        return [
            recipe_row(guid, slot)
            for guid, slot in self.slots.items()
            if (slot != BAG_SLOT) == banked
        ]

    def item_plan(self, banked):
        """(plan, pairs) of the real item plan over one side of the counter."""
        rows = self.rows(banked)
        extras = shadow.Extras(
            open_quest_items={"Zug": frozenset()},
            templates={
                ENTRY: {
                    "item_class": itemplan.C_RECIPE,
                    "subclass": 4,
                    "bonding": 0,
                    "inventory_type": 0,
                    "item_level": 25,
                    "req_level": 0,
                    "required_skill": BLACKSMITHING,
                    "required_skill_rank": RANK,
                    "container_slots": 0,
                    "fire_res": 0,
                    "stats": {},
                }
            },
            instance_soulbound={KEPT: False, MOVED: False},
            fire_gear=frozenset(),
            bank_free={"Zug": 20},
            family_skills={"Zug": ((BLACKSMITHING, self.zug, 150),)},
            guild_crafters=(("Bigzug", "blacksmithing", self.mate),),
        )
        return shadow.banked_plan(["Zug"], "Zug", rows, [], {"Zug": 16}, extras)

    def crafter_route(self):
        """guid -> taker, from the real crafter route over both copies."""
        people = [
            crafters.Person("Zug", {BLACKSMITHING: self.zug}, 60, True, True),
            crafters.Person("Bigzug", {BLACKSMITHING: self.mate}, 60, False, True),
        ]
        copies = [
            crafters.Recipe("Zug", g, ENTRY, "Plans", BLACKSMITHING, RANK, SPELL)
            for g in self.slots
        ]
        picks = crafters.route(
            copies,
            crafters.register(people, 2),
            people,
            crafters.known_from_rows([]),
            crafters.DEFAULT_SOON_GAP,
        )
        return {g: p.taker for g, p in picks.items() if p.routed}

    def visit(self):
        """One stop at the bank: the commands it writes for the moved copy."""
        if self.slots[MOVED] == BAG_SLOT:
            plan_, _pairs = self.item_plan(banked=False)
            if plan_.decisions[0].route == itemplan.BANK_PERSONAL:
                self.slots[MOVED] = BANK_SLOT
                return [bank.DEPOSIT]
            return []
        plan_, pairs = self.item_plan(banked=True)
        routes = frozenset({itemplan.GIVE, itemplan.SELL_VENDOR})
        storage = bank.storage_from(
            {"Zug": {"blacksmithing": self.zug}},
            routed=self.crafter_route(),
            plan_leaves=shadow.class9_from_bank(plan_, pairs, routes),
            plan_stays=shadow.stays_banked(plan_, pairs),
        )
        out = bank.plan(
            bank.members_from_rows(self.rows(banked=True), ["Zug"]),
            bank.family_from_skills({"Zug": {"blacksmithing": self.zug}}),
            storage=storage,
        )
        moves = [m for m in out.moves if m.guid == MOVED and m.verb == bank.WITHDRAW]
        if moves:
            self.slots[MOVED] = BAG_SLOT
        return [m.verb for m in moves]


class TheFourTripsOfOneRecipe(unittest.TestCase):
    def test_the_two_rules_really_disagree_about_it(self):
        realm = Realm()
        self.assertEqual({MOVED: "Bigzug"}, realm.crafter_route())
        plan_, _pairs = realm.item_plan(banked=False)
        self.assertEqual(
            {(itemplan.BANK_PERSONAL, "R9")},
            {(d.route, d.rule) for d in plan_.decisions},
        )

    def test_the_replay_puts_it_down_once_and_leaves_it_there(self):
        realm = Realm()
        verbs = [
            verb for _trip in TRIPS for _stop in range(2) for verb in realm.visit()
        ]
        self.assertEqual([bank.DEPOSIT], verbs)

    def test_a_crafter_the_plan_names_still_gets_the_banked_copy(self):
        # Zug's own skill cannot reach it; Bigzug can learn it today.
        realm = Realm(zug=0, mate=130)
        realm.slots[MOVED] = BANK_SLOT
        self.assertEqual([bank.WITHDRAW], realm.visit())

    def test_a_recipe_the_holder_can_learn_now_still_comes_out(self):
        realm = Realm(zug=125)
        realm.slots[MOVED] = BANK_SLOT
        self.assertEqual([bank.WITHDRAW], realm.visit())


if __name__ == "__main__":
    unittest.main()
