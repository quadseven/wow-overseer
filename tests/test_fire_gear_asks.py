"""Tests for Molten Core fire-resistance dungeon asks (#4750)."""

import datetime
import unittest

import fireplan
import guildrun
import guildsocial

NOW = datetime.datetime(2026, 12, 30, 14, 0, 0)
DOORS = guildrun.doors()


def _member(
    name: str,
    guild: str = "GuildA",
    class_id: int = 1,
    level: int = 60,
    tree: str = "Protection",
    shield: bool = True,
    keys=frozenset(),
) -> guildrun.Member:
    return guildrun.Member(
        name=name,
        guild=guild,
        level=level,
        class_id=class_id,
        tree=tree,
        target_tree=tree,
        map_id=0,
        grouped=False,
        group_leader=False,
        in_combat=False,
        alive=True,
        online=True,
        race=1,
        zone_id=1519,
        has_weapon=True,
        has_shield=shield,
        has_tank_kit=shield,
        keys=keys,
    )


def _mate(
    name: str,
    guild: str = "GuildA",
    class_id: int = 1,
    level: int = 60,
    tree: str = "Protection",
    shield: bool = True,
    keys=frozenset(),
) -> guildsocial.Mate:
    return guildsocial.Mate(
        member=_member(name, guild, class_id, level, tree, shield, keys=keys),
        x=0.0,
        y=0.0,
        gear={},
    )


class TestFireGearAsks(unittest.TestCase):
    def test_proved_drops_limited_to_succeeding_doors(self):
        keywords = {d.keyword for d in guildsocial.FIRE_DROPS}
        self.assertEqual(keywords, {"blackrock-depths", "dire-maul-west-north"})
        entries = {d.entry for d in guildsocial.FIRE_DROPS}
        self.assertTrue({11767, 11812, 18397}.issubset(entries))

    def test_plate_tank_gets_brd_and_dm_west_needs_and_skips_owned(self):
        tank = _mate("TankOne", class_id=1, tree="Protection")
        needs = guildsocial.needs_for(
            tank,
            {},
            DOORS,
            "alliance",
            fire_role=fireplan.TANK,
            fire_owned_entries=frozenset(),
            fire_slot_fire={},
            allow_healer_fire=False,
        )
        fire_needs = [n for n in needs if n.fire_gear]
        by_kw = {n.keyword: n for n in fire_needs}
        self.assertIn("blackrock-depths", by_kw)
        self.assertEqual(by_kw["blackrock-depths"].entry, 11812)
        self.assertIn("dire-maul-west-north", by_kw)
        self.assertEqual(by_kw["dire-maul-west-north"].entry, 18397)
        self.assertFalse(by_kw["blackrock-depths"].exempt_bad_record)
        self.assertTrue(
            guildsocial.ask_reason(by_kw["blackrock-depths"]).startswith(
                guildsocial.FIRE_REASON_PREFIX
            )
        )

        # Already owning both BRD pieces in personal bank skips BRD cleanly.
        needs_after = guildsocial.needs_for(
            tank,
            {},
            DOORS,
            "alliance",
            fire_role=fireplan.TANK,
            fire_owned_entries=frozenset({11812, 11767}),
            fire_slot_fire={14: 12, 8: 10},
            allow_healer_fire=False,
        )
        fire_after = [n for n in needs_after if n.fire_gear]
        self.assertEqual([n.keyword for n in fire_after], ["dire-maul-west-north"])

    def test_tanks_first_healers_unlock_only_when_guild_tanks_at_half_target(self):
        fire_seats = {
            "MainTank": fireplan.MAIN_TANK,
            "OffTank": fireplan.TANK,
            "HealOne": fireplan.HEALER,
        }
        seat_guilds = {n: "GuildA" for n in fire_seats}

        # MainTank below half of 200 (100): healers stay locked.
        low_rows = [
            {
                "name": "MainTank",
                "entry": 11767,
                "InventoryType": 9,
                "subclass": 4,
                "fire_res": 10,
                "class_id": 1,
            },
            {
                "name": "OffTank",
                "entry": 99001,
                "InventoryType": 5,
                "subclass": 4,
                "fire_res": 60,
                "class_id": 1,
            },
        ]
        entries, slots, totals = guildsocial.fire_seat_totals(fire_seats, low_rows)
        self.assertNotIn(
            "GuildA", guildsocial.healers_unlocked(fire_seats, seat_guilds, totals)
        )

        healer = _mate("HealOne", class_id=5, tree="Holy", shield=False)
        locked_needs = guildsocial.needs_for(
            healer,
            {},
            DOORS,
            "alliance",
            fire_role=fireplan.HEALER,
            fire_owned_entries=entries.get("HealOne", frozenset()),
            fire_slot_fire=slots.get("HealOne"),
            allow_healer_fire=False,
        )
        self.assertFalse(any(n.fire_gear for n in locked_needs))

        # MainTank at 100 (>= 200 // 2) and OffTank at 60 (>= 120 // 2): healers unlock.
        ready_rows = low_rows + [
            {
                "name": "MainTank",
                "entry": 99002,
                "InventoryType": 5,
                "subclass": 4,
                "fire_res": 90,
                "class_id": 1,
            },
        ]
        entries2, slots2, totals2 = guildsocial.fire_seat_totals(fire_seats, ready_rows)
        self.assertIn(
            "GuildA", guildsocial.healers_unlocked(fire_seats, seat_guilds, totals2)
        )
        unlocked_needs = guildsocial.needs_for(
            healer,
            {},
            DOORS,
            "alliance",
            fire_role=fireplan.HEALER,
            fire_owned_entries=entries2.get("HealOne", frozenset()),
            fire_slot_fire=slots2.get("HealOne"),
            allow_healer_fire=True,
        )
        self.assertTrue(any(n.fire_gear for n in unlocked_needs))

    def test_plate_tank_ignores_leather_fire_pieces_in_totals(self):
        fire_seats = {"MainTank": fireplan.MAIN_TANK}
        rows = [
            {
                "name": "MainTank",
                "entry": 18325,
                "InventoryType": 1,
                "subclass": 2,
                "fire_res": 100,
                "class_id": 1,
            },
            {
                "name": "MainTank",
                "entry": 11767,
                "InventoryType": 9,
                "subclass": 4,
                "fire_res": 10,
                "class_id": 1,
            },
        ]
        _entries, _slots, totals = guildsocial.fire_seat_totals(fire_seats, rows)
        self.assertEqual(totals["MainTank"], 10)

    def test_attunement_and_class_quest_rank_ahead_of_fire_gear(self):
        tank = _mate("TankOne", class_id=1, tree="Protection")
        fire_need = guildsocial.Need(
            member="TankOne",
            keyword="blackrock-depths",
            item="Cape of the Fire Salamander",
            entry=11812,
            gain=12.0,
            fire_gear=True,
            slot="back",
        )
        class_need = guildsocial.Need(
            member="TankOne",
            keyword="scholomance",
            item="Warrior Class Quest",
            quest=99999,
            class_quest=True,
        )
        attune_need = guildsocial.Need(
            member="TankOne",
            keyword="blackrock-depths",
            item="Attunement to the Core",
            quest=7848,
            attunement=True,
        )
        self.assertLess(attune_need.rank, class_need.rank)
        self.assertLess(class_need.rank, fire_need.rank)

        # In plan_pass, a tank with a class quest asks for its class quest, not fire gear.
        healer = _mate("HealOne", class_id=5, tree="Holy", shield=False)
        dps1 = _mate(
            "DpsOne",
            class_id=8,
            tree="Frost",
            shield=False,
            keys=frozenset({18249}),
        )
        dps2 = _mate("DpsTwo", class_id=4, tree="Combat", shield=False)
        dps3 = _mate("DpsThree", class_id=3, tree="Marksmanship", shield=False)
        mates = [tank, healer, dps1, dps2, dps3]
        result = guildsocial.plan_pass(
            mates,
            {},
            [],
            [],
            {"TankOne": [class_need, fire_need]},
            DOORS,
            {},
            NOW,
            room=2,
            can_form=True,
            cleared={("GuildA", "blackrock-depths")},
        )
        self.assertEqual(len(result.posts), 1)
        self.assertEqual(result.posts[0].target, "scholomance")

    def test_raid_held_seat_never_posts_fire_ask(self):
        tank = _mate("TankOne", class_id=1, tree="Protection")
        fire_need = guildsocial.Need(
            member="TankOne",
            keyword="blackrock-depths",
            item="Cape of the Fire Salamander",
            entry=11812,
            gain=12.0,
            fire_gear=True,
            slot="back",
        )
        result = guildsocial.plan_pass(
            [tank],
            {"TankOne": guildrun.SEATED_IN_RAID},
            [],
            [],
            {"TankOne": [fire_need]},
            DOORS,
            {},
            NOW,
            room=2,
            can_form=True,
            cleared={("GuildA", "blackrock-depths")},
        )
        self.assertEqual(result.posts, ())

    def test_daily_per_seat_and_per_guild_throttle(self):
        tank1 = _mate("TankOne", class_id=1, tree="Protection")
        tank2 = _mate("TankTwo", class_id=1, tree="Protection")
        healer = _mate("HealOne", class_id=5, tree="Holy", shield=False)
        dps1 = _mate(
            "DpsOne",
            class_id=8,
            tree="Frost",
            shield=False,
            keys=frozenset({18249}),
        )
        dps2 = _mate("DpsTwo", class_id=4, tree="Combat", shield=False)
        mates = [tank1, tank2, healer, dps1, dps2]
        need1 = guildsocial.Need(
            member="TankOne",
            keyword="blackrock-depths",
            item="Cape of the Fire Salamander",
            entry=11812,
            gain=12.0,
            fire_gear=True,
            slot="back",
        )
        need2 = guildsocial.Need(
            member="TankTwo",
            keyword="dire-maul-west-north",
            item="Elder Magus Pendant",
            entry=18397,
            gain=10.0,
            fire_gear=True,
            slot="neck",
        )
        needs = {"TankOne": [need1], "TankTwo": [need2]}
        cleared = {("GuildA", "blackrock-depths"), ("GuildA", "dire-maul-west-north")}

        # Seat already asked today -> TankOne skipped, TankTwo asks.
        res_seat = guildsocial.plan_pass(
            mates,
            {},
            [],
            [],
            needs,
            DOORS,
            {},
            NOW,
            room=3,
            can_form=True,
            cleared=cleared,
            fire_asks_today={"GuildA": 1},
            fire_askers_today=frozenset({"TankOne"}),
        )
        self.assertEqual(len(res_seat.posts), 1)
        self.assertEqual(res_seat.posts[0].asker, "TankTwo")
        self.assertEqual(res_seat.posts[0].target, "dire-maul-west-north")

        # Guild already at daily cap -> neither tank posts a fire-gear ask.
        res_cap = guildsocial.plan_pass(
            mates,
            {},
            [],
            [],
            needs,
            DOORS,
            {},
            NOW,
            room=3,
            can_form=True,
            cleared=cleared,
            fire_asks_today={"GuildA": guildsocial.FIRE_ASKS_PER_GUILD_DAY},
            fire_askers_today=frozenset(),
        )
        self.assertEqual(res_cap.posts, ())


if __name__ == "__main__":
    unittest.main()
