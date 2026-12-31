"""A bag-room errand starts for a member it can serve (#4106).

The start asked the bags of the whole family, while the counter is chosen only
from the members near the leader. With the one full member a continent away the
leader walked to town, waited for the family, and nothing of that member's was
ever sold. The errand for letters of bought gear did the same: the mail step
serves only who stands at the mailbox with room for the letter.
"""

import ast
import asyncio
import dataclasses
import types
import unittest

import guildjobs
import situation
import test_townerrand as harness
import townerrand as te

NAMES = ["Bork", "Grug"]
ROOM = te.BAG_PRESSURE_WHY
INSTANCE = 429
DOOR = guildjobs.entrances()[str(INSTANCE)]


def at(x, y=0.0, map_id=0):
    return {"map_id": map_id, "pos_x": x, "pos_y": y}


class WhoAtTheFloorIsOutOfReach(unittest.TestCase):
    def test_every_full_member_far_off_is_named(self):
        pos = {"Ash": at(0), "Birch": at(5000), "Cedar": at(0, map_id=1)}
        self.assertEqual(
            ["Birch", "Cedar"],
            te.floor_out_of_reach(ROOM, ["Cedar", "Birch"], pos, "Ash"),
        )

    def test_one_full_member_beside_the_leader_is_enough_to_go(self):
        pos = {"Ash": at(0), "Birch": at(5000), "Cedar": at(20)}
        self.assertEqual(
            [], te.floor_out_of_reach(ROOM, ["Birch", "Cedar"], pos, "Ash")
        )

    def test_a_full_leader_is_in_its_own_reach(self):
        pos = {"Ash": at(0), "Birch": at(5000)}
        self.assertEqual([], te.floor_out_of_reach(ROOM, ["Ash", "Birch"], pos, "Ash"))

    def test_a_member_its_stone_brings_to_the_counter_is_in_reach(self):
        pos = {"Ash": at(0), "Birch": at(5000)}
        self.assertEqual(
            [], te.floor_out_of_reach(ROOM, ["Birch"], pos, "Ash", brought=["Birch"])
        )

    def test_a_missing_reading_holds_nobody_back(self):
        self.assertEqual(
            [], te.floor_out_of_reach(ROOM, ["Birch"], {"Ash": at(0)}, "Ash")
        )
        self.assertEqual(
            [], te.floor_out_of_reach(ROOM, ["Birch"], {"Birch": at(9000)}, "Ash")
        )
        self.assertEqual([], te.floor_out_of_reach(ROOM, [], {"Ash": at(0)}, "Ash"))

    def test_an_errand_for_another_reason_is_never_judged(self):
        pos = {"Ash": at(0), "Birch": at(5000)}
        for why in ("bought gear waits in the mailbox for Birch", te.LOOP_WHY + "x"):
            self.assertEqual([], te.floor_out_of_reach(why, ["Birch"], pos, "Ash"))


class WhoOnlyTheSharedInnReaches(unittest.TestCase):
    HOME = harness.STORMWIND_BIND

    def far(self, pos, why=ROOM, home=HOME):
        return te.gathers_at_home(why, home, sorted(pos), pos, "Ash")

    def test_a_member_across_the_sea_or_past_the_walk_back(self):
        pos = {"Ash": at(0, map_id=1), "Birch": at(0), "Cedar": at(1600, map_id=1)}
        self.assertEqual(("Birch", "Cedar"), self.far(pos))

    def test_a_member_who_walks_back_is_no_reason(self):
        self.assertEqual((), self.far({"Ash": at(0), "Birch": at(1400)}))

    def test_only_for_bag_room_and_the_leaders_own_inn(self):
        pos = {"Ash": at(0), "Birch": at(0, map_id=1)}
        self.assertEqual((), self.far(pos, why=te.LOOP_WHY + "x"))
        self.assertEqual((), self.far(pos, home={}))
        self.assertEqual((), self.far(pos, home={"map_id": 0, "x": 0.0, "y": 0.0}))

    def test_a_missing_reading_is_no_reason(self):
        self.assertEqual(
            (), te.gathers_at_home(ROOM, self.HOME, NAMES, {"Bork": at(0)}, "Grug")
        )
        self.assertEqual(
            (), te.gathers_at_home(ROOM, self.HOME, NAMES, {"Grug": at(0)}, "Grug")
        )


class TheStart(unittest.TestCase):
    def setUp(self):
        self.h = harness.TheAdapter("test_a_waiting_sale_starts_after_half_an_hour")
        self.h.setUp()
        self.said, self.aimed, self.missed = [], [], []
        # The bridge's own judgement; most tests here answer in its place.
        self.needs_room = self.h.ns["_bag_errand_needed"]
        self.stops = [{"map_id": 0, "x": 300.0, "y": 0.0, "name": "Near Vendor"}]
        self.h.ns.update(
            dataclasses=dataclasses,
            guildjobs=guildjobs,
            situation=situation,
            log=types.SimpleNamespace(
                info=lambda fmt, *a: self.said.append(fmt % a if a else fmt)
            ),
            _campaign_waiting=lambda names: True,
            _bag_errand_needed=lambda *a: True,
            _mail_gear_holders=lambda names: {},
            _fetch_free_slots=lambda names: {"Bork": 1, "Grug": 9},
            _at_floor=lambda names, free: [n for n in names if free.get(n, 9) <= 3],
            _fetch_errand_vendor_stops=lambda leader, standing: self.stops,
            _solo_bank_wait=lambda *a: (),
            _solo_bank_missed=lambda owner, names, state, floor, now: (
                self.missed.append((state.why, floor))
            ),
        )

        async def aim(names, leader, positions, free, in_run):
            self.aimed.append((leader, free["Bork"], in_run))
            return 1

        self.h.fam._aim_stranded_bag_pressure_members = aim

    def start(self, bork, state=None, grug=None):
        self.h.positions = {"Grug": grug or at(0), "Bork": bork}
        return asyncio.run(
            self.h.ns["_town_errand_start"](
                self.h.fam, state or te.State(), NAMES, "Grug", False, self.h.now, ""
            )
        )

    def test_a_family_whose_full_member_is_far_off_is_not_sent(self):
        state = self.start(at(5000))
        self.assertFalse(state.active)
        self.assertEqual([], self.h.jobs)
        self.assertEqual([], self.h.hearths)
        # The far member gets its own walk instead.
        self.assertEqual([("Grug", 1, False)], self.aimed)
        self.assertTrue(
            any("Bork" in line and "not going" in line for line in self.said)
        )

    def test_it_counts_as_a_missed_errand_and_is_asked_again_soon(self):
        state = self.start(at(5000))
        self.assertEqual([(te.BAG_PRESSURE_WHY, ["Bork"])], self.missed)
        self.assertTrue(state.unlanded)
        self.assertEqual(self.h.now, state.ended)
        asked = {
            "now": self.h.now + te.UNLANDED_RETRY_SECONDS,
            "in_run": False,
            "mail_gear": {},
            "facts": {},
            "bag_pressure_needed": True,
        }
        self.assertEqual(te.BAG_PRESSURE_WHY, te.should_start(state, **asked))

    def test_a_run_before_it_does_not_ask_again_on_every_pass(self):
        ended = te.State(ended=self.h.now - 9000.0, ran_since=True)
        state = self.start(at(5000), ended)
        self.assertFalse(state.ran_since)

    def test_the_bank_choice_reads_other_bags_and_hides_nobody(self):
        # The bank read counts only the members with the leader.
        self.h.ns.update(
            _fetch_errand_banker_stops=lambda *a: [],
            _bank_first_reads=lambda names, here: ({"Grug": 0}, 0, {"Grug": 9}, {}),
        )
        self.assertFalse(self.start(at(5000)).active)
        self.assertEqual([("Grug", 1, False)], self.aimed)

    def test_a_family_with_its_full_member_beside_it_is_sent(self):
        state = self.start(at(30))
        self.assertTrue(state.active)
        self.assertEqual(["town run"], self.h.jobs)
        self.assertEqual([], self.aimed)

    def test_a_family_inside_an_instance_is_read_at_its_door(self):
        # An instance's own coordinates compare with nothing outside it.
        inside, map_id = at(50, 160, INSTANCE), DOOR["map"]
        door = at(DOOR["x"] + 10, DOOR["y"], map_id)
        far = at(DOOR["x"] + 5000, DOOR["y"], map_id)
        self.stops[0].update(map_id=map_id, x=DOOR["x"] + 300, y=DOOR["y"])
        for name, bork, grug, sent in (
            ("both inside", at(55, 160, INSTANCE), inside, True),
            ("the leader inside, the member at the door", door, inside, True),
            ("the leader at the door, the member inside", inside, door, True),
            ("the leader inside, the member far from the door", far, inside, False),
        ):
            with self.subTest(name):
                self.h.jobs.clear()
                self.aimed.clear()
                self.assertEqual(sent, self.start(bork, grug=grug).active)
                self.assertEqual(sent, not self.aimed)

    def test_a_full_member_whose_stone_lands_at_the_counter_is_sent_for(self):
        home = dict(harness.STORMWIND_BIND)
        self.h.home = home
        bind = situation.Point(home["map_id"], home["x"], home["y"], 96.0)
        self.h.binds = {"Bork": bind, "Grug": bind}
        self.h.ns["_hearth_hub_kept"] = lambda *a: True
        state = self.start(at(5000))
        self.assertTrue(state.active)
        self.assertEqual([], self.aimed)

    def scattered(self, casts=True, bork_map=0):
        """Grug across the sea from the inn both are bound at."""
        home = dict(harness.STORMWIND_BIND)
        self.h.home = home
        self.h.capital = lambda standing: {
            "map_id": 1,
            "x": 400.0,
            "y": 0.0,
            "z": 0.0,
        }
        bind = situation.Point(home["map_id"], home["x"], home["y"], 96.0)
        self.h.binds = {"Bork": bind, "Grug": bind}
        self.asked = []

        def kept(hub, leader, names, positions, reads):
            self.asked.append(bool(hub.get("bind")))
            return casts and bool(hub.get("bind"))

        self.h.ns["_hearth_hub_kept"] = kept
        return self.start(at(5000, map_id=bork_map), grug=at(0, map_id=1))

    def test_a_scattered_family_gathers_at_the_inn_it_shares(self):
        # A banker near the leader is no help to the member across the sea.
        self.h.ns.update(
            _fetch_errand_banker_stops=lambda *a: self.fail("no banker is asked"),
            _bank_first_reads=lambda *a: self.fail("no bank plan is asked"),
        )
        state = self.scattered()
        self.assertTrue(state.active)
        self.assertTrue(state.hub.get("bind"))
        self.assertEqual("", state.route)
        self.assertEqual({"Bork", "Grug"}, set(self.h.hearths))
        self.assertEqual([], self.aimed)
        self.assertTrue(any("gathers at the inn" in line for line in self.said))

    def test_a_stone_that_cannot_cast_keeps_the_errand_as_it_was(self):
        state = self.scattered(casts=False)
        self.assertFalse(state.active)
        self.assertEqual([], self.h.hearths)
        self.assertEqual([("Grug", 1, False)], self.aimed)

    def test_an_inn_released_unlanded_lately_is_not_asked_for(self):
        self.h.ns["_TOWN_ERRAND_RELEASED"] = {
            "|".join(NAMES): [(dict(harness.STORMWIND_BIND), self.h.now - 60)]
        }
        self.scattered()
        self.assertNotIn(True, self.asked)

    def test_an_errand_for_another_reason_is_not_judged_by_bags(self):
        self.h.ns["_bag_errand_needed"] = lambda *a: False
        self.h.ns["_mail_gear_holders"] = lambda names: {"Grug": 1}
        self.assertTrue(self.start(at(5000)).active)
        self.assertEqual([], self.aimed)

    def only_letters(self, facts=None, **letters):
        """Letters of bought gear are the only reason to go, past `facts`."""
        self.notes = []
        self.h.ns.update(
            _bag_errand_needed=lambda *a: False,
            _campaign_waiting=lambda names: False,
            _fetch_gearup_facts=lambda names: facts or {},
            _mail_gear_holders=lambda names: dict(letters),
            # No shortage of food and drink, the reason asked for last.
            towntrip=types.SimpleNamespace(
                members_from_rows=lambda *a: [], shop_supply_gaps=lambda members: ()
            ),
            _log_changed=lambda prefix, notes, key=(), capped=True: self.notes.extend(
                notes
            ),
        )
        module = ast.Module(
            body=harness._functions("_letters_the_errand_serves"), type_ignores=[]
        )
        exec(compile(module, "bridge.py", "exec"), self.h.ns)  # noqa: S102 - bridge.py's own source

    def test_an_away_members_letters_alone_start_nothing(self):
        self.only_letters(Bork=1)
        state = self.start(at(5000))
        self.assertFalse(state.active)
        self.assertEqual([], self.h.jobs)
        # Not a missed errand: another reason may start one on the next pass.
        self.assertEqual(0.0, state.ended)
        self.assertEqual(1, len(self.notes))
        self.assertIn("Bork, who is too far from Grug", self.notes[0])

    def test_letters_of_a_member_on_another_map_start_nothing(self):
        self.only_letters(Bork=1)
        self.assertFalse(self.start(at(0, map_id=1)).active)

    def test_one_member_in_reach_starts_it_and_only_its_letters_are_named(self):
        self.only_letters(Bork=1, Grug=2)
        self.assertEqual(te.MAIL_WHY + "Grug", self.start(at(5000)).why)
        self.assertEqual(te.MAIL_WHY + "Bork, Grug", self.start(at(30)).why)

    def test_a_member_whose_stone_lands_at_the_mailbox_starts_it(self):
        self.only_letters(Bork=1)
        home = dict(harness.STORMWIND_BIND)
        self.h.home = home
        self.h.ns["_fetch_capital_hub"] = lambda *a: {}
        bind = situation.Point(home["map_id"], home["x"], home["y"], 96.0)
        self.h.binds = {"Bork": bind}
        self.assertEqual(te.MAIL_WHY + "Bork", self.start(at(5000)).why)
        self.h.hearthed = {"Bork"}
        self.assertFalse(self.start(at(5000)).active)

    def test_a_member_with_no_reading_starts_it_as_before(self):
        self.only_letters(Bork=1)
        self.h.positions = {"Grug": at(0)}
        state = asyncio.run(
            self.h.ns["_town_errand_start"](
                self.h.fam, te.State(), NAMES, "Grug", False, self.h.now, ""
            )
        )
        self.assertEqual(te.MAIL_WHY + "Bork", state.why)

    def test_a_letter_for_a_member_with_no_free_slot_starts_nothing(self):
        self.only_letters(Bork=1)
        self.h.ns["_fetch_free_slots"] = lambda names: {"Bork": 0, "Grug": 9}
        state = self.start(at(30))
        self.assertFalse(state.active)
        self.assertIn("Bork, who has no free bag slot", self.notes[0])
        # The letter is not forgotten: one free slot, and the errand goes.
        self.h.ns["_fetch_free_slots"] = lambda names: {"Bork": 1, "Grug": 9}
        self.assertEqual(te.MAIL_WHY + "Bork", self.start(at(30), state).why)

    def test_an_unread_bag_count_holds_nothing_back(self):
        self.only_letters(Bork=1)
        self.h.ns["_fetch_free_slots"] = lambda names: {"Grug": 9}
        self.assertEqual(te.MAIL_WHY + "Bork", self.start(at(30)).why)

    def test_a_waiting_campaign_sends_the_full_member_for_room_then_its_mail(self):
        self.only_letters(Bork=1)
        self.h.ns.update(
            _campaign_waiting=lambda names: True,
            _bag_errand_needed=self.needs_room,
            _bag_hold_stuck=lambda *a: (),
            _fetch_free_slots=lambda names: {"Bork": 0, "Grug": 9},
        )
        state = self.start(at(30))
        self.assertEqual(ROOM, state.why)
        steps = te.steps_for(state.why)
        self.assertLess(steps.index(te.VENDOR), steps.index(te.MAIL))

    def test_the_next_reason_is_asked_for(self):
        self.only_letters(facts=harness.FACTS, Bork=1)
        why = self.start(at(5000)).why
        self.assertTrue(why.endswith("short of gear with gold to spend"), why)


if __name__ == "__main__":
    unittest.main()
