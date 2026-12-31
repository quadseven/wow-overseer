"""Molten Core seats at 60 owing an actionable class quest sit out new 5-man
guild runs within a bound (#4431).

Mirrors guildrun.attune_holds (#4152) with five bounds:
  (a) only seats of the Molten Core list at level 60;
  (b) held for 6 hours without a step forward on that quest, then runnable
      for 6 hours (12-hour cycle), resetting if the quest advances;
  (c) a seat whose class quest itself needs that dungeon is not held out of
      that dungeon;
  (d) a run already formed is never broken;
  (e) tanks and healers stay held too, unless that leaves a guild with fewer
      than 3 runnable tanks or 3 runnable healers: then it yields for the tanks
      of that guild, and for as many of its healers as are missing.
"""

import asyncio
import unittest
from unittest import mock

import guildrun
import guildsocial
from test_guildsocial import ask, yes
from test_guildsocial_bridge import _Self, bridge, facts, row

HOUR = 3600.0
MINUTE = 60.0


def mc_row(
    name: str,
    class_id: int = 1,
    level: int = 60,
    guild: str = "Oakwatch",
    target_tree: str = "Protection",
    tree: str = "",
    has_shield: int = 1,
    has_tank_kit: int = 1,
    online: int = 1,
    health: int = 100,
    in_combat: int = 0,
    map_id: int = 0,
) -> dict:
    """Invented guild member row with explicit MC seat + tank metadata."""
    played = tree or target_tree
    talents = None
    if class_id == 1 and played == "Protection":
        talents = "12301"
    elif class_id == 5 and played == "Holy":
        talents = "14913"
    r = row(name, level, class_id, guild_name=guild, talent_spells=talents)
    r.update(
        guild_name=guild,
        target_tree=target_tree,
        has_shield=has_shield,
        has_tank_kit=has_tank_kit,
        online=online,
        health=health,
        in_combat=in_combat,
        map_id=map_id,
        worn_slots=14,
        gear_ilvl=60.0,
    )
    return r


def invented_party_rows(guild: str = "Oakwatch") -> list:
    """Five invented level-60 members (tank, healer, 3 dps) for a social pass."""
    return [
        mc_row("Alder", class_id=1, target_tree="Protection", guild=guild),
        mc_row(
            "Bramble",
            class_id=5,
            target_tree="Holy",
            has_shield=0,
            has_tank_kit=0,
            guild=guild,
        ),
        mc_row(
            "Cedar",
            class_id=8,
            target_tree="Frost",
            has_shield=0,
            has_tank_kit=0,
            guild=guild,
        ),
        mc_row(
            "Dusk",
            class_id=9,
            target_tree="Destruction",
            has_shield=0,
            has_tank_kit=0,
            guild=guild,
        ),
        mc_row(
            "Elm",
            class_id=4,
            target_tree="Combat",
            has_shield=0,
            has_tank_kit=0,
            guild=guild,
        ),
        # Three extra runnable tanks so holding Alder/other seats keeps >= 3 tanks
        mc_row("Fern", class_id=1, target_tree="Protection", guild=guild),
        mc_row("Gorse", class_id=1, target_tree="Protection", guild=guild),
        mc_row("Hazel", class_id=1, target_tree="Protection", guild=guild),
    ]


def invented_answers(ask_id: int = 7) -> list:
    return [
        yes(1, ask_id, "Bramble", "healer"),
        yes(2, ask_id, "Cedar", "dps"),
        yes(3, ask_id, "Dusk", "dps"),
        yes(4, ask_id, "Elm", "dps"),
    ]


def social_pass(
    this,
    rows=None,
    asks=None,
    answers=None,
    due_by=None,
    quest_rows=None,
):
    written = []
    this._class_hold_due_by = dict(due_by or {})

    def the_facts(bounds):
        out = facts()
        out["rows"] = invented_party_rows() if rows is None else rows
        out["asks"] = (
            [
                ask(
                    7,
                    "Alder",
                    guild="Oakwatch",
                    target="scholomance",
                    target_label="Scholomance",
                )
            ]
            if asks is None
            else asks
        )
        out["answers"] = invented_answers(7) if answers is None else answers
        if quest_rows is not None:
            out["quests"] = guildsocial.quests_by_name(quest_rows)
        return out

    def write(social):
        written.append(social)
        return 55 if social.form else 0

    stubs = {
        "_guild_run_gate": lambda: {"uptime": 99999, "latest": []},
        "_guild_runs_in_flight": lambda: 0,
        "_fetch_guild_social_facts": the_facts,
        "_write_guild_social": write,
        "_guild_social_names": lambda: set(),
        "_guild_seat_gains": lambda names, levels: {},
    }
    asks_only = mock.patch.object(bridge.seatlift, "enabled", lambda: False)
    with mock.patch.multiple(bridge, **stubs), asks_only:
        asyncio.run(bridge.Bridge._guild_social_once(this))
    return written[0]


class BoundAOnlyMcSeatsAtSixty(unittest.TestCase):
    def test_mc_seat_at_60_is_held_and_clocked(self):
        rows = [
            mc_row(
                "Dusk",
                class_id=9,
                level=60,
                target_tree="Destruction",
                has_shield=0,
                has_tank_kit=0,
            ),
        ]
        held, clock = guildrun.class_quest_holds(
            {"Dusk": (7623, ("mark-a",))}, {}, 1000.0, rows=rows
        )
        self.assertEqual(held, frozenset({"Dusk"}))
        self.assertEqual(clock, {"Dusk": (1000.0, (7623, ("mark-a",)))})

    def test_mc_seat_below_60_is_not_held_or_clocked(self):
        rows = [
            mc_row(
                "Dusk",
                class_id=9,
                level=59,
                target_tree="Destruction",
                has_shield=0,
                has_tank_kit=0,
            ),
        ]
        held, clock = guildrun.class_quest_holds(
            {"Dusk": (7623, ("mark-a",))}, {}, 1000.0, rows=rows
        )
        self.assertEqual((held, clock), (frozenset(), {}))

    def test_non_mc_member_at_60_is_not_held_or_clocked(self):
        rows = [
            mc_row(
                "Wanderer",
                class_id=9,
                level=60,
                target_tree="",
                tree="Destruction",
                has_shield=0,
                has_tank_kit=0,
            ),
        ]
        held, clock = guildrun.class_quest_holds(
            {"Wanderer": (7623, ("mark-a",))}, {}, 1000.0, rows=rows
        )
        self.assertEqual((held, clock), (frozenset(), {}))

    def test_seat_no_longer_due_is_forgotten(self):
        rows = [
            mc_row(
                "Dusk",
                class_id=9,
                level=60,
                target_tree="Destruction",
                has_shield=0,
                has_tank_kit=0,
            ),
        ]
        held, clock = guildrun.class_quest_holds(
            {}, {"Dusk": (1000.0, (7623, ("mark-a",)))}, 1001.0, rows=rows
        )
        self.assertEqual((held, clock), (frozenset(), {}))


class BoundBSixHourCycleAndProgressReset(unittest.TestCase):
    def setUp(self):
        self.rows = [
            mc_row(
                "Dusk",
                class_id=9,
                level=60,
                target_tree="Destruction",
                has_shield=0,
                has_tank_kit=0,
            ),
        ]
        self.mark_a = (7623, ("step-1",))
        self.mark_b = (7623, ("step-2",))

    def test_constants_match_six_hour_hold_and_six_hour_runnable_window(self):
        self.assertEqual(guildrun.CLASS_HOLD_SECONDS, 6 * 3600)
        self.assertEqual(guildrun.CLASS_HOLD_EVERY_SECONDS, 12 * 3600)

    def test_released_at_six_hours_and_reheld_at_twelve_hours(self):
        start = 1000.0
        held, clock = guildrun.class_quest_holds(
            {"Dusk": self.mark_a},
            {"Dusk": (start, self.mark_a)},
            start + 6 * HOUR - 1,
            rows=self.rows,
        )
        self.assertEqual(held, frozenset({"Dusk"}))

        held, clock = guildrun.class_quest_holds(
            {"Dusk": self.mark_a}, clock, start + 6 * HOUR, rows=self.rows
        )
        self.assertEqual(held, frozenset())
        self.assertEqual(clock, {"Dusk": (start, self.mark_a)})

        held, clock = guildrun.class_quest_holds(
            {"Dusk": self.mark_a}, clock, start + 12 * HOUR - 1, rows=self.rows
        )
        self.assertEqual(held, frozenset())

        again = start + 12 * HOUR
        held, clock = guildrun.class_quest_holds(
            {"Dusk": self.mark_a}, clock, again, rows=self.rows
        )
        self.assertEqual(held, frozenset({"Dusk"}))
        self.assertEqual(clock, {"Dusk": (again, self.mark_a)})

    def test_step_forward_resets_the_hold_clock(self):
        start = 1000.0
        at_five_hours = start + 5 * HOUR
        held, clock = guildrun.class_quest_holds(
            {"Dusk": self.mark_b},
            {"Dusk": (start, self.mark_a)},
            at_five_hours,
            rows=self.rows,
        )
        self.assertEqual(held, frozenset({"Dusk"}))
        self.assertEqual(clock, {"Dusk": (at_five_hours, self.mark_b)})
        # Still held 5h59m after the step forward (well past original 6h)
        held, _ = guildrun.class_quest_holds(
            {"Dusk": self.mark_b}, clock, at_five_hours + 6 * HOUR - 1, rows=self.rows
        )
        self.assertEqual(held, frozenset({"Dusk"}))


class BoundETankFloorYield(unittest.TestCase):
    def test_tank_stays_held_when_guild_keeps_three_runnable_tanks(self):
        rows = [
            mc_row("Alder", class_id=1, target_tree="Protection"),
            mc_row("Fern", class_id=1, target_tree="Protection"),
            mc_row("Gorse", class_id=1, target_tree="Protection"),
            mc_row("Hazel", class_id=1, target_tree="Protection"),
            mc_row(
                "Bramble", class_id=5, target_tree="Holy", has_shield=0, has_tank_kit=0
            ),
            *(healer(n) for n in ("Clover", "Daisy", "Elder")),
        ]
        due = {"Alder": (1795, ("m1",)), "Bramble": (5742, ("m2",))}
        held, _ = guildrun.class_quest_holds(due, {}, 1000.0, rows=rows)
        self.assertEqual(held, frozenset({"Alder", "Bramble"}))

    def test_hold_yields_for_tanks_when_guild_would_drop_below_three_tanks(self):
        rows = [
            mc_row("Alder", class_id=1, target_tree="Protection"),
            mc_row("Fern", class_id=1, target_tree="Protection"),
            mc_row("Gorse", class_id=1, target_tree="Protection"),
            mc_row(
                "Bramble", class_id=5, target_tree="Holy", has_shield=0, has_tank_kit=0
            ),
            mc_row(
                "Dusk",
                class_id=9,
                target_tree="Destruction",
                has_shield=0,
                has_tank_kit=0,
            ),
            *(healer(n) for n in ("Clover", "Daisy", "Elder")),
        ]
        due = {
            "Alder": (1795, ("m1",)),
            "Bramble": (5742, ("m2",)),
            "Dusk": (7623, ("m3",)),
        }
        held, clock = guildrun.class_quest_holds(due, {}, 1000.0, rows=rows)
        # Holding Alder leaves only 2 runnable tanks (Fern, Gorse) -> Alder yields;
        # healer (Bramble) and dps (Dusk) stay held.
        self.assertEqual(held, frozenset({"Bramble", "Dusk"}))
        self.assertNotIn("Alder", clock)

    def test_already_held_tanks_do_not_count_as_runnable_tanks(self):
        rows = [
            mc_row("Alder", class_id=1, target_tree="Protection"),
            mc_row("Fern", class_id=1, target_tree="Protection"),
            mc_row("Gorse", class_id=1, target_tree="Protection"),
            mc_row("Hazel", class_id=1, target_tree="Protection"),
        ]
        # Hazel is already in a guild run -> only 3 runnable tanks before hold;
        # holding Alder would leave 2 -> Alder yields.
        held, _ = guildrun.class_quest_holds(
            {"Alder": (1795, ("m1",))},
            {},
            1000.0,
            rows=rows,
            already_held=frozenset({"Hazel"}),
        )
        self.assertEqual(held, frozenset())

    def test_tank_yield_is_scoped_per_guild(self):
        rows = [
            # Oakwatch: 3 runnable tanks -> Alder yields
            mc_row("Alder", class_id=1, target_tree="Protection", guild="Oakwatch"),
            mc_row("Fern", class_id=1, target_tree="Protection", guild="Oakwatch"),
            mc_row("Gorse", class_id=1, target_tree="Protection", guild="Oakwatch"),
            # Ashvale: 4 runnable tanks -> Ironbark stays held
            mc_row("Ironbark", class_id=1, target_tree="Protection", guild="Ashvale"),
            mc_row("Juniper", class_id=1, target_tree="Protection", guild="Ashvale"),
            mc_row("Kestrel", class_id=1, target_tree="Protection", guild="Ashvale"),
            mc_row("Larch", class_id=1, target_tree="Protection", guild="Ashvale"),
        ]
        due = {"Alder": (1795, ("m1",)), "Ironbark": (1795, ("m2",))}
        held, _ = guildrun.class_quest_holds(due, {}, 1000.0, rows=rows)
        self.assertEqual(held, frozenset({"Ironbark"}))


def healer(name: str, guild: str = "Oakwatch", **over) -> dict:
    return mc_row(
        name,
        class_id=5,
        target_tree="Holy",
        guild=guild,
        has_shield=0,
        has_tank_kit=0,
        **over,
    )


class BoundEHealerFloorYield(unittest.TestCase):
    """A guild whose free healers all owe a class quest forms no group (#2422)."""

    OWED = (5742, ("m",))

    def held(self, due, rows, since=None, **kw):
        return guildrun.class_quest_holds(
            dict.fromkeys(due, self.OWED), since or {}, 50_000.0, rows=rows, **kw
        )

    def test_healers_stay_held_while_three_others_can_run(self):
        rows = [healer(n) for n in ("Bramble", "Clover", "Daisy", "Elder")]
        self.assertEqual(self.held(["Bramble"], rows)[0], {"Bramble"})

    def test_only_as_many_healers_go_as_are_missing(self):
        rows = [healer(n) for n in ("Bramble", "Clover", "Daisy", "Elder", "Fennel")]
        held, clock = self.held(["Bramble", "Clover", "Daisy"], rows)
        self.assertEqual(len(held), 2)
        self.assertEqual(set(clock), set(held))

    def test_the_healer_held_longest_goes_first(self):
        rows = [healer(n) for n in ("Bramble", "Clover", "Daisy", "Elder")]
        since = {
            "Bramble": (49_000.0, self.OWED),
            "Clover": (40_000.0, self.OWED),
        }
        held, clock = self.held(["Bramble", "Clover"], rows, since)
        self.assertEqual(held, {"Bramble"})
        self.assertEqual(clock["Clover"], since["Clover"])

    def test_the_same_healer_stays_free_on_the_next_passes(self):
        rows = [healer(n) for n in ("Bramble", "Clover", "Daisy", "Elder")]
        due = dict.fromkeys(("Bramble", "Clover"), self.OWED)
        clock, freed = {}, []
        for i in range(6):
            held, clock = guildrun.class_quest_holds(
                due, clock, 1000.0 + 60 * i, rows=rows
            )
            freed.append(set(due) - held)
        self.assertEqual([len(f) for f in freed], [1] * 6)
        self.assertEqual(freed[1:], [freed[1]] * 5)

    def test_a_healer_another_hold_keeps_is_not_free(self):
        rows = [healer(n) for n in ("Bramble", "Clover", "Daisy", "Elder")]
        held, _ = self.held(["Bramble"], rows, already_held=frozenset({"Elder"}))
        self.assertEqual(held, frozenset())

    def test_a_healer_who_cannot_run_now_is_not_let_go(self):
        rows = [healer("Bramble", in_combat=1), healer("Clover")]
        self.assertEqual(self.held(["Bramble"], rows)[0], {"Bramble"})

    def test_the_floor_is_each_guilds_own(self):
        rows = [healer("Bramble")]
        rows += [healer(n, "Ashvale") for n in ("Clover", "Daisy", "Elder", "Fennel")]
        self.assertEqual(self.held(["Bramble", "Clover"], rows)[0], {"Clover"})


class BoundCQuestNeedsThatDungeon(unittest.TestCase):
    def test_class_quest_doors_reads_class_quest_needs_and_book_spawns(self):
        needs = {
            "Dusk": [
                guildsocial.Need(
                    member="Dusk",
                    keyword="dire-maul-east-east",
                    item="The First Trial",
                    quest=9678,
                    class_quest=True,
                ),
                guildsocial.Need(
                    member="Dusk",
                    keyword="scholomance",
                    item="Some Drop",
                    entry=12345,
                    gain=10.0,
                    class_quest=False,
                ),
            ]
        }
        doors_map = guildrun.class_quest_doors(needs)
        self.assertEqual(doors_map, {"Dusk": frozenset({"dire-maul-east-east"})})

    def test_seat_is_not_held_out_of_dungeon_its_quest_needs_but_is_held_out_of_others(
        self,
    ):
        # Dire Maul East zone id from guildsocial.guildrun_zones()
        dm_zone = guildsocial.guildrun_zones()["dire-maul-east-east"]
        # Warlock class mask = 1 << (9 - 1) = 256
        warlock_mask = 1 << 8
        quest_rows = [
            {
                "name": "Dusk",
                "quest": 7631,
                "title": "Dreadsteed of Xoroth",
                "zone": dm_zone,
                "allowable_classes": warlock_mask,
            }
        ]
        due_by = {None: {"Dusk": (7631, ("step-1",))}}

        # Other dungeon (Stratholme): Dusk is held out, yes withdrawn, run does not form
        social_other = social_pass(
            _Self(),
            asks=[
                ask(
                    7,
                    "Alder",
                    guild="Oakwatch",
                    target="scholomance",
                    target_label="Scholomance",
                )
            ],
            due_by=due_by,
            quest_rows=quest_rows,
        )
        self.assertIsNone(social_other.form)
        self.assertEqual(social_other.withdraw, (3,))

        # Dire Maul East (needed by Dusk's own class quest): Dusk is NOT held, run forms!
        social_needed = social_pass(
            _Self(),
            asks=[
                ask(
                    7,
                    "Alder",
                    guild="Oakwatch",
                    target="dire-maul-east-east",
                    target_label="Dire Maul East",
                )
            ],
            due_by=due_by,
            quest_rows=quest_rows,
        )
        self.assertIsNotNone(social_needed.form)
        self.assertIn("Dusk", social_needed.form.composition.names)


class BoundDAndBridgeWiringAndLogging(unittest.TestCase):
    def test_already_formed_run_is_never_broken(self):
        held, _lent, _needs = bridge._hold_bag_room(
            {"Dusk": "in a guild run"},
            set(),
            {},
            {"Dusk"},
            guildrun.MC_CLASS_QUEST_HOLD,
        )
        self.assertEqual(held["Dusk"], "in a guild run")

    def test_social_pass_holds_due_seat_logs_one_line_and_releases_after_six_hours(
        self,
    ):
        this = _Self()
        due_by = {None: {"Dusk": (7623, ("step-1",))}}
        with self.assertLogs(bridge.log, level="INFO") as cm:
            social = social_pass(this, due_by=due_by)
        self.assertIsNone(social.form)
        self.assertEqual(social.withdraw, (3,))
        self.assertIn("Dusk", this._class_hold_since)
        hold_lines = [line for line in cm.output if "class-quest hold" in line]
        self.assertEqual(len(hold_lines), 1)
        self.assertIn("Dusk", hold_lines[0])

        # Past 6 hours without progress -> runnable again
        this._class_hold_since = {
            "Dusk": (
                bridge.time.monotonic() - guildrun.CLASS_HOLD_SECONDS - MINUTE,
                (7623, ("step-1",)),
            )
        }
        social_after = social_pass(this, due_by=due_by)
        self.assertIsNotNone(social_after.form)
        self.assertIn("Dusk", social_after.form.composition.names)

    def test_old_picker_skips_held_mc_seat(self):
        this = _Self()
        this._class_owed_by = {}
        this._class_board = None
        this._class_hold_due_by = {None: {"Dusk": (7623, ("step-1",))}}
        seen = []
        the_facts = facts()
        the_facts.update(
            rows=[
                mc_row(
                    "Dusk",
                    class_id=9,
                    level=60,
                    target_tree="Destruction",
                    has_shield=0,
                    has_tank_kit=0,
                ),
                mc_row(
                    "Cedar",
                    class_id=8,
                    level=60,
                    target_tree="Frost",
                    has_shield=0,
                    has_tank_kit=0,
                ),
            ],
            bag_room={},
        )

        def pools(members, doors):
            seen.extend(m.name for m in members)
            return []

        with (
            mock.patch.multiple(
                bridge,
                _guild_run_gate=lambda: {"uptime": 99999, "latest": []},
                _guild_runs_in_flight=lambda: 0,
                _fetch_guild_run_facts=lambda bounds: the_facts,
            ),
            mock.patch.object(guildrun, "pools", pools),
        ):
            asyncio.run(bridge.Bridge._guild_run_once(this))
        self.assertEqual(seen, ["Cedar"])

    def test_bridge_persists_class_hold_clock_in_memo_store(self):
        with open(bridge.__file__, encoding="utf-8") as fh:
            text = fh.read()
        self.assertRegex(
            text, r'_class_hold_since[^\n]*=\s*_ClockMemo\(\s*"class_hold"'
        )
        self.assertIn('"_class_hold_since"', text)

    def test_restored_clock_survives_startup_before_first_jobs_pass(self):
        """A hold that began 5.5h ago, restored across a restart, must NOT be
        wiped by a guild run pass before the first guild jobs pass runs; one
        hour later (6.5h total without progress) the seat must be runnable."""
        mark = (7623, ("step-1",))
        t0 = 100_000.0
        # 1. Original hold began 5.5 hours before restart (t0 - 5.5h)
        saved_start = t0 - 5.5 * HOUR
        restored = {"Dusk": (saved_start, mark)}

        this = _Self()
        this._class_hold_since = dict(restored)
        this._class_hold_due_by = {}
        this._class_hold_seen_by = {}

        # 2. First guild run pass right after restart (at t0), while
        #    _class_hold_due_by is still empty: must NOT erase Dusk's clock!
        with mock.patch.object(bridge.time, "monotonic", lambda: t0):
            social_startup = social_pass(this, due_by={})
        self.assertIn("Dusk", this._class_hold_since)
        self.assertEqual(this._class_hold_since["Dusk"], (saved_start, mark))
        self.assertIsNotNone(social_startup.form)

        # 3. Guild jobs pass runs and reports Dusk still owing the same quest/mark.
        due_after_jobs = {None: {"Dusk": mark}}
        this._class_hold_seen_by = {
            None: frozenset({"Alder", "Bramble", "Cedar", "Dusk", "Elm"})
        }

        # 4. Guild run pass 1 hour later (t0 + 1h = 6.5h since hold began):
        #    Dusk is past the 6h hold ceiling and MUST be runnable!
        with mock.patch.object(bridge.time, "monotonic", lambda: t0 + 1.0 * HOUR):
            social_later = social_pass(this, due_by=due_after_jobs)
        self.assertIsNotNone(social_later.form)
        self.assertIn("Dusk", social_later.form.composition.names)

    def test_clock_survives_missing_row_and_dropped_cohort_and_forgets_when_cleared(
        self,
    ):
        mark = (7623, ("step-1",))
        t0 = 100_000.0
        this = _Self()
        this._class_hold_since = {"Dusk": (t0 - 2 * HOUR, mark)}
        this._class_hold_due_by = {None: {"Dusk": mark}}
        this._class_hold_seen_by = {None: frozenset({"Dusk", "Cedar"})}

        # Missing from rows for one pass -> clock entry kept
        with mock.patch.object(bridge.time, "monotonic", lambda: t0):
            bridge._class_quest_held(
                this,
                {
                    "rows": [
                        mc_row(
                            "Cedar",
                            class_id=8,
                            target_tree="Frost",
                            has_shield=0,
                            has_tank_kit=0,
                        )
                    ]
                },
            )
        self.assertIn("Dusk", this._class_hold_since)

        # Cohort dropped after failed plan -> clock entry still kept
        bridge._drop_class_plan(this, None)
        with mock.patch.object(bridge.time, "monotonic", lambda: t0):
            bridge._class_quest_held(this, {"rows": invented_party_rows()})
        self.assertIn("Dusk", this._class_hold_since)

        # Cohort jobs pass runs and confirms Dusk no longer owes -> forgotten
        this._class_hold_due_by = {None: {}}
        this._class_hold_seen_by = {None: frozenset({"Dusk", "Cedar"})}
        with mock.patch.object(bridge.time, "monotonic", lambda: t0):
            bridge._class_quest_held(this, {"rows": invented_party_rows()})
        self.assertNotIn("Dusk", this._class_hold_since)

    def test_attune_clock_survives_startup_before_first_jobs_pass(self):
        t0 = 100_000.0
        this = _Self()
        this._attune_hold_since = {"Dusk": t0 - 30 * MINUTE}
        this._attune_due = frozenset()
        with mock.patch.object(bridge.time, "monotonic", lambda: t0):
            held = bridge._attune_held(this, {"rows": invented_party_rows()})
        self.assertEqual(held, frozenset())
        self.assertIn("Dusk", this._attune_hold_since)


if __name__ == "__main__":
    unittest.main()
