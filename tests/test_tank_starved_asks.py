"""Keep tanks out of BG queues for open dungeon asks and cap tank-starved asks (#4863).

Tests:
- (a) Tanks leave / stay out of BG queues when their guild has an open dungeon
  ask lacking a tank.
- (b) A guild does not open more tank-needing dungeon asks than its available
  tanks (free tanks plus tanks held only by a waiting BG queue).
- Deadlock guard: when every tank is in a waiting BG queue and no ask is open,
  the guild still opens one ask and one tank leaves its queue.
- (c) At most as many tanks leave queues as asks lack one, longest-waiting first.
- (d) A tank already inside an active battleground is never pulled out.
"""

import unittest

import guildjobs
import guildrun
import guildsocial as gs
import pvpgear
from test_guildsocial import (
    HOLY,
    MAGE,
    PRIEST,
    PROTECTION,
    ROGUE,
    WARRIOR,
    ask,
    mate,
    plan,
)

DOOR = "dire-maul-east-east"
DOOR_2 = "scholomance"
AV_MAP = pvpgear.BATTLEGROUNDS["av"].map_id
AV_VENDOR = next(v for v, (bg, _) in pvpgear.PVP_VENDORS.items() if bg == "av")


def seeker(name, guild="Cave", faction="Alliance", honor=2000, price=13000):
    offer = pvpgear.Offer(
        entry=19000,
        vendor=AV_VENDOR,
        honor=price,
        row={"item_name": "Test Blade", "required_level": 60},
        maps=frozenset({0}),
        vendor_name="Test Officer",
    )
    upgrade = pvpgear.Upgrade(
        entry=19000,
        name="Test Blade",
        gain=10.0,
        share=0.5,
        offer=offer,
    )
    return pvpgear.Seeker(
        name=name,
        guild=guild,
        level=60,
        honor=honor,
        upgrade=upgrade,
        faction=faction,
        idle=True,
    )


def queued_row(name, age_minutes, bg="av"):
    return guildjobs.Recent(
        name=name,
        action=pvpgear.ACTION,
        age_minutes=age_minutes,
        status="delivered",
        command="bg-queue %s" % bg,
        result='{"outcome":"queued"}',
    )


def tank_mate(name, guild="Cave"):
    return mate(
        name,
        60,
        WARRIOR,
        guild=guild,
        talent_spells=PROTECTION,
        has_shield=1,
        worn_slots=12,
    )


def dps_mate(name, cls=ROGUE, guild="Cave"):
    return mate(name, 60, cls, guild=guild)


def need(name, keyword=DOOR):
    return gs.Need(name, keyword, "Loot", entry=2, gain=6.0, slot="chest", preraid=True)


class TankReleasesFromBgQueue(unittest.TestCase):
    """pvpgear.tank_releases and pvpgear.gate(..., tank_needed=...)."""

    def test_releases_at_most_ask_count_longest_waiting_first(self):
        seekers = [seeker("TankShort"), seeker("TankMid"), seeker("TankLong")]
        recent = [
            queued_row("TankShort", 10),
            queued_row("TankMid", 25),
            queued_row("TankLong", 40),
        ]
        maps = {"TankShort": 0, "TankMid": 0, "TankLong": 0}
        tanks = {"TankShort", "TankMid", "TankLong"}

        # 1 open ask needing a tank -> only the longest-waiting tank (40m) comes out.
        released_one = pvpgear.tank_releases(seekers, {"Cave": 1}, recent, maps, tanks)
        self.assertEqual(released_one, frozenset({"TankLong"}))

        # 2 open asks needing tanks -> the 2 longest-waiting tanks come out; 3rd stays.
        released_two = pvpgear.tank_releases(seekers, {"Cave": 2}, recent, maps, tanks)
        self.assertEqual(released_two, frozenset({"TankLong", "TankMid"}))

        # Gate emits LEAVE for the released tank and keeps the others WAITING.
        aims = pvpgear.plan_aims(seekers)
        moves = {
            n: pvpgear.next_move(a, maps.get(n), False, recent) for n, a in aims.items()
        }
        out_aims, out_moves, _ = pvpgear.gate(
            aims, moves, seekers, {"av": 2}, recent, maps, tank_needed=released_one
        )
        self.assertEqual(out_moves["TankLong"].kind, pvpgear.LEAVE)
        self.assertEqual(out_moves["TankMid"].kind, pvpgear.WAITING)
        self.assertEqual(out_moves["TankShort"].kind, pvpgear.WAITING)
        self.assertIn("TankLong", out_aims)

    def test_never_pulls_a_tank_out_of_a_battleground_that_has_begun(self):
        seekers = [seeker("TankInside"), seeker("TankWaiting")]
        recent = [
            queued_row("TankInside", 50),
            queued_row("TankWaiting", 15),
        ]
        # TankInside is already inside Alterac Valley (map 30).
        maps = {"TankInside": AV_MAP, "TankWaiting": 0}
        tanks = {"TankInside", "TankWaiting"}

        released = pvpgear.tank_releases(seekers, {"Cave": 1}, recent, maps, tanks)
        self.assertEqual(released, frozenset({"TankWaiting"}))

        # Even if explicitly passed in tank_needed, gate leaves TankInside INSIDE.
        aims = pvpgear.plan_aims(seekers)
        moves = {
            n: pvpgear.next_move(a, maps.get(n), False, recent) for n, a in aims.items()
        }
        _, out_moves, _ = pvpgear.gate(
            aims, moves, seekers, {"av": 2}, recent, maps, tank_needed={"TankInside"}
        )
        self.assertEqual(out_moves["TankInside"].kind, pvpgear.INSIDE)

    def test_other_guild_tanks_are_untouched(self):
        seekers = [
            seeker("CaveTank", guild="Cave", faction="Alliance"),
            seeker("BonkTank", guild="Bonkers", faction="Horde"),
        ]
        recent = [queued_row("CaveTank", 20), queued_row("BonkTank", 45)]
        maps = {"CaveTank": 0, "BonkTank": 0}
        released = pvpgear.tank_releases(
            seekers, {"Cave": 1}, recent, maps, {"CaveTank", "BonkTank"}
        )
        self.assertEqual(released, frozenset({"CaveTank"}))

    def test_three_passes_with_one_ask_releases_exactly_one_and_never_full_bags(self):
        # Three queued tanks: TankFullBags (50m, full bags -> not in answerable_tanks),
        # TankLong (35m, answerable), TankShort (15m, answerable). One ask lacks a tank.
        seekers = [seeker("TankFullBags"), seeker("TankLong"), seeker("TankShort")]
        maps = {"TankFullBags": 0, "TankLong": 0, "TankShort": 0}
        answerable = {"TankLong", "TankShort"}

        # Pass 1: TankLong leaves (longest-waiting answerable); TankFullBags and TankShort stay.
        recent_p1 = [
            queued_row("TankFullBags", 40),
            queued_row("TankLong", 30),
            queued_row("TankShort", 15),
        ]
        rel1 = pvpgear.tank_releases(seekers, {"Cave": 1}, recent_p1, maps, answerable)
        self.assertEqual(rel1, frozenset({"TankLong"}))
        aims = pvpgear.plan_aims(seekers)
        moves1 = {n: pvpgear.next_move(a, 0, False, recent_p1) for n, a in aims.items()}
        _, out1, _ = pvpgear.gate(
            aims, moves1, seekers, {"av": 2}, recent_p1, maps, tank_needed=rel1
        )
        self.assertEqual(out1["TankLong"].kind, pvpgear.LEAVE)
        self.assertEqual(out1["TankShort"].kind, pvpgear.WAITING)
        self.assertEqual(out1["TankFullBags"].kind, pvpgear.WAITING)

        # Pass 2: TankLong left 2m ago (now unqueued and free); TankShort and TankFullBags still queued.
        # TankLong counts first against the 1-ask need, so TankShort is NOT pulled out.
        recent_p2 = [
            queued_row("TankFullBags", 42),
            queued_row("TankLong", 32),
            guildjobs.Recent(
                name="TankLong",
                action=pvpgear.ACTION,
                age_minutes=2,
                status="delivered",
                command="bg-leave av",
                result='{"outcome":"left"}',
            ),
            queued_row("TankShort", 17),
        ]
        rel2 = pvpgear.tank_releases(seekers, {"Cave": 1}, recent_p2, maps, answerable)
        self.assertEqual(rel2, frozenset({"TankLong"}))
        moves2 = {n: pvpgear.next_move(a, 0, False, recent_p2) for n, a in aims.items()}
        _, out2, _ = pvpgear.gate(
            aims, moves2, seekers, {"av": 2}, recent_p2, maps, tank_needed=rel2
        )
        self.assertNotIn("TankLong", out2)
        self.assertEqual(out2["TankShort"].kind, pvpgear.WAITING)
        self.assertEqual(out2["TankFullBags"].kind, pvpgear.WAITING)

        # Pass 3: Even after leave cooldown expires, TankLong stays kept out while the ask
        # still lacks a tank, and TankShort still stays in its queue.
        recent_p3 = [
            queued_row("TankFullBags", 44),
            queued_row("TankLong", pvpgear.LEAVE_COOLDOWN_MINUTES + 20),
            guildjobs.Recent(
                name="TankLong",
                action=pvpgear.ACTION,
                age_minutes=pvpgear.LEAVE_COOLDOWN_MINUTES + 1,
                status="delivered",
                command="bg-leave av",
                result='{"outcome":"left"}',
            ),
            queued_row("TankShort", 35),
        ]
        rel3 = pvpgear.tank_releases(seekers, {"Cave": 1}, recent_p3, maps, answerable)
        self.assertEqual(rel3, frozenset({"TankLong"}))
        moves3 = {n: pvpgear.next_move(a, 0, False, recent_p3) for n, a in aims.items()}
        _, out3, _ = pvpgear.gate(
            aims, moves3, seekers, {"av": 2}, recent_p3, maps, tank_needed=rel3
        )
        self.assertNotIn("TankLong", out3)
        self.assertEqual(out3["TankShort"].kind, pvpgear.WAITING)
        self.assertEqual(out3["TankFullBags"].kind, pvpgear.WAITING)


class CapAsksAndDeadlockGuard(unittest.TestCase):
    """guildsocial.plan_pass caps tank-needing asks to free + releasable tanks."""

    def test_caps_open_tank_needing_asks_to_free_tanks(self):
        mates = [
            tank_mate("Tank1"),
            dps_mate("Dps1", ROGUE),
            dps_mate("Dps2", MAGE),
        ]
        needs = {
            "Dps1": [need("Dps1", DOOR)],
            "Dps2": [need("Dps2", DOOR_2)],
        }
        # 1 free tank, 1 ask already open lacking a tank -> do not open a 2nd ask.
        existing = [ask(1, "Dps1", target=DOOR, roles="tank,healer,dps,dps")]
        out = plan(
            mates,
            asks=existing,
            needs=needs,
            cleared={("Cave", DOOR), ("Cave", DOOR_2)},
            room=6,
        )
        self.assertEqual(list(out.posts), [])

    def test_no_free_and_no_releasable_tanks_opens_no_tank_needing_ask(self):
        mates = [
            tank_mate("BusyTank"),
            dps_mate("Dps1", ROGUE),
        ]
        held = {"BusyTank": guildrun.IN_A_RUN}
        needs = {"Dps1": [need("Dps1", DOOR)]}
        out = plan(mates, held=held, needs=needs, room=6)
        self.assertEqual(list(out.posts), [])

    def test_deadlock_guard_all_tanks_in_bg_queues_still_opens_one_ask_and_releases_one_tank(
        self,
    ):
        # Round 1: all tanks are held only by waiting BG queues; 0 open asks.
        mates = [
            tank_mate("TankLong"),
            tank_mate("TankShort"),
            dps_mate("Dps1", ROGUE),
            mate("Heal1", 60, PRIEST, talent_spells=HOLY, worn_slots=12),
        ]
        held = {
            "TankLong": "refused a run just now",
            "TankShort": "refused a run just now",
        }
        needs = {"Dps1": [need("Dps1", DOOR)]}
        out = plan(
            mates,
            held=held,
            needs=needs,
            room=6,
            releasable_tanks=frozenset({"TankLong", "TankShort"}),
        )
        # Guild opens an ask despite 0 free tanks because 2 tanks are releasable.
        self.assertEqual(len(out.posts), 1)
        self.assertIn(gs.TANK, gs.roles_of(out.posts[0].roles_needed))

        # Round 2: pvpgear sees that 1 open ask lacking a tank and pulls out ONLY
        # the longest-waiting tank (TankLong), leaving TankShort in its queue.
        seekers = [seeker("TankLong"), seeker("TankShort")]
        recent = [queued_row("TankLong", 35), queued_row("TankShort", 12)]
        maps = {"TankLong": 0, "TankShort": 0}
        released = pvpgear.tank_releases(
            seekers, {"Cave": 1}, recent, maps, {"TankLong", "TankShort"}
        )
        self.assertEqual(released, frozenset({"TankLong"}))
        aims = pvpgear.plan_aims(seekers)
        moves = {
            n: pvpgear.next_move(a, maps.get(n), False, recent) for n, a in aims.items()
        }
        _, out_moves, _ = pvpgear.gate(
            aims, moves, seekers, {"av": 2}, recent, maps, tank_needed=released
        )
        self.assertEqual(out_moves["TankLong"].kind, pvpgear.LEAVE)
        self.assertEqual(out_moves["TankShort"].kind, pvpgear.WAITING)


if __name__ == "__main__":
    unittest.main()
