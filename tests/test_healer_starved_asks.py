"""A healer waiting in a battleground queue comes out for a dungeon ask that
lacks only what it plays (#4863's rule for tanks, for healers).

- An ask no free healer answers names the queued healers who could answer it.
- At most as many leave as asks lack one, the longest waiting first.
- One already inside a battleground, or held for something else too, stays.
- The held healers are named in the log, so a missing healer has a reason.
"""

import types
import unittest

import guildsocial as gs
import pvpgear
from test_guildsocial import HOLY, MAGE, PRIEST, ROGUE, ask, mate, plan, yes
from test_tank_starved_asks import AV_MAP, DOOR, dps_mate, queued_row, seeker, tank_mate

QUEUE = "refused a run just now"


def healer(name, guild="Cave", level=60):
    return mate(name, level, PRIEST, guild=guild, talent_spells=HOLY, worn_slots=12)


def short(mates, held, releasable, answers=(), asks=None, **kw):
    asks = [ask(1, "Dps1", target=DOOR)] if asks is None else asks
    return plan(
        mates,
        held=held,
        asks=asks,
        answers=list(answers),
        releasable_healers=frozenset(releasable),
        **kw,
    ).healers_short


class AnAskWithoutAHealerNamesTheQueuedOnes(unittest.TestCase):
    def party(self, *healers):
        return [dps_mate("Dps1"), dps_mate("Dps2", MAGE), tank_mate("Tank1"), *healers]

    def test_the_queued_healers_of_the_guild_who_fit_the_door(self):
        mates = self.party(
            healer("Queued1"),
            healer("Queued2"),
            healer("Low", level=30),
            healer("Other", guild="Bonkers"),
        )
        names = ("Queued1", "Queued2", "Low", "Other")
        self.assertEqual(
            short(mates, dict.fromkeys(names, QUEUE), names),
            {"Cave": (1, frozenset({"Queued1", "Queued2"}))},
        )

    def test_a_free_healer_answers_and_nobody_leaves_the_queue(self):
        mates = self.party(healer("Queued"), healer("Free"))
        self.assertEqual(short(mates, {"Queued": QUEUE}, {"Queued"}), {})

    def test_an_ask_with_its_healer_wants_no_other(self):
        mates = self.party(healer("Queued"), healer("Said"))
        said = [yes(1, 1, "Said", gs.HEALER)]
        self.assertEqual(short(mates, {"Queued": QUEUE}, {"Queued"}, said), {})

    def test_one_healer_who_took_its_yes_back_is_not_named_again(self):
        mates = self.party(healer("Queued"))
        said = [yes(1, 1, "Queued", gs.HEALER, state="withdrawn")]
        self.assertEqual(short(mates, {"Queued": QUEUE}, {"Queued"}, said), {})

    def test_an_asker_who_cannot_come_wants_nobody(self):
        mates = self.party(healer("Queued"))
        held = {"Queued": QUEUE, "Dps1": gs.ON_A_GUILD_JOB}
        self.assertEqual(short(mates, held, {"Queued"}), {})

    def test_a_healer_held_for_more_than_the_queue_is_not_named(self):
        mates = self.party(healer("Queued"))
        self.assertEqual(short(mates, {"Queued": QUEUE}, ()), {})


class TheHealerLeavesTheQueue(unittest.TestCase):
    def gate(self, released, maps):
        seekers = [seeker("Long"), seeker("Short")]
        recent = [queued_row("Long", 40), queued_row("Short", 10)]
        aims = pvpgear.plan_aims(seekers)
        moves = {
            n: pvpgear.next_move(a, maps.get(n), False, recent) for n, a in aims.items()
        }
        return pvpgear.gate(
            aims, moves, seekers, {"av": 2}, recent, maps, healer_needed=released
        )[1]

    def test_one_ask_takes_the_longest_waiting_out_and_leaves_the_other(self):
        seekers = [seeker("Long"), seeker("Short")]
        recent = [queued_row("Long", 40), queued_row("Short", 10)]
        maps = {"Long": 0, "Short": 0}
        released = pvpgear.healer_releases(
            seekers, {"Cave": (1, frozenset({"Long", "Short"}))}, recent, maps
        )
        self.assertEqual(released, frozenset({"Long"}))
        moves = self.gate(released, maps)
        self.assertEqual(moves["Long"].kind, pvpgear.LEAVE)
        self.assertIn("needs a healer", moves["Long"].said)
        self.assertEqual(moves["Short"].kind, pvpgear.WAITING)

    def test_one_inside_a_battleground_stays(self):
        maps = {"Long": AV_MAP, "Short": 0}
        self.assertEqual(
            pvpgear.healer_releases(
                [seeker("Long")], {"Cave": (1, frozenset({"Long"}))}, [], maps
            ),
            frozenset(),
        )
        self.assertEqual(self.gate({"Long"}, maps)["Long"].kind, pvpgear.INSIDE)

    def test_nothing_short_releases_nobody(self):
        self.assertEqual(
            pvpgear.healer_releases([seeker("Long")], {}, [], {}), frozenset()
        )


class TheHeldHealersAreNamed(unittest.TestCase):
    def test_each_guilds_healers_with_what_holds_them(self):
        mates = [healer("Ann"), healer("Bea"), healer("Cid"), mate("Dan", 60, ROGUE)]
        held = {"Ann": QUEUE, "Bea": "sells", "Dan": QUEUE}
        self.assertEqual(
            gs.healer_census(mates, held, queued={"Ann"}),
            "Cave: Ann waits in a battleground queue, Bea sells, Cid free",
        )

    def test_a_guild_without_healers_says_nothing(self):
        dan = types.SimpleNamespace(name="Dan", member=mate("Dan", 60, ROGUE).member)
        self.assertEqual(gs.healer_census([dan], {}), "")


if __name__ == "__main__":
    unittest.main()
