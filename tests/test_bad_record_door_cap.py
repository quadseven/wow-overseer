"""A dungeon with a bad realm-wide record is capped to once per guild in 24 hours (#4863).

When fewer than one in three of a door's last 10 entered guild runs on the
realm in 7 days were cleared AND those 10 runs averaged 10 or more deaths per
run, a guild starts that door at most once in 24 hours and its members move to
their next choice. The rule reads overseer_guild_run, names no dungeon in code,
frees itself once the record improves, and exempts a member's class quest or
attunement need.
"""

import datetime
import unittest

import guildrun
import guildsocial as gs
import seatlift
from test_guildsocial import (
    MAGE,
    NOW,
    ROGUE,
    mate,
    plan,
)

DOOR_A = "scholomance"
DOOR_B = "dire-maul-east-east"


def entered(
    keyword,
    outcome,
    deaths,
    hours_ago,
    guild="Cave",
    *,
    started_hours_ago=None,
    run_id=None,
):
    """One ended entered run row, shaped like bridge._fetch_guild_run_facts."""
    ended_at = NOW - datetime.timedelta(hours=hours_ago)
    created_at = (
        NOW - datetime.timedelta(hours=started_hours_ago)
        if started_hours_ago is not None
        else ended_at - datetime.timedelta(minutes=30)
    )
    return {
        "id": run_id if run_id is not None else int(10000 - hours_ago * 10),
        "guild": guild,
        "keyword": keyword,
        "band": "60-64",
        "composition": "spec-tank/spec-healer",
        "state": "ended",
        "outcome": outcome,
        "deaths": deaths,
        "created_at": created_at,
        "ended_at": ended_at,
    }


def bad_ten(keyword=DOOR_A, *, cleared=3, deaths_each=10, guild="Bonkers", start_h=30):
    """Ten entered runs in 7 days with `cleared` clears and `deaths_each` deaths each."""
    rows = []
    for i in range(10):
        outcome = "cleared" if i < cleared else "wiped"
        rows.append(
            entered(keyword, outcome, deaths_each, start_h + i * 2, guild=guild)
        )
    return rows


# Older clears so level-order tiering treats both doors as cleared and orders by need.
LONG_AGO = [
    entered(k, "cleared", 0, 24 * 9, guild=g)
    for k in (DOOR_A, DOOR_B, gs.ATTUNEMENT_DOOR)
    for g in ("Cave", "Bonkers")
]


def need(name, keyword, item="Robe", gain=6.0, **kw):
    return gs.Need(
        name, keyword, item, entry=2, gain=gain, slot="chest", preraid=True, **kw
    )


def asked(rows, mates=None, needs=None, active=(), changed=None):
    mates = mates or [mate("Auren", 60, ROGUE)]
    full = [*rows, *LONG_AGO]
    return plan(
        mates,
        needs=needs
        or {
            "Auren": [need("Auren", DOOR_A, gain=9.0), need("Auren", DOOR_B, gain=6.0)]
        },
        cleared=guildrun.cleared_doors(full),
        door_runs=guildrun.guild_doors(full, NOW, changed, active=active),
    ).posts


class BadRecordThreshold(unittest.TestCase):
    """Realm-wide 10-run / 7-day bad-record gate in guildrun.guild_doors."""

    def rests(self, rows, guild="Cave", keyword=DOOR_A, *, active=(), changed=None):
        found = guildrun.guild_doors(rows, NOW, changed, active=active).get(
            (guild, keyword)
        )
        return bool(found and found.rests(NOW))

    def test_fewer_than_ten_entered_runs_does_not_trigger_24h_cap(self):
        # 9 bad runs (0 cleared, 20 deaths each), Cave ran once 13h ago (past 12h loss rest).
        rows = [entered(DOOR_A, "wiped", 20, 13, guild="Cave", started_hours_ago=13.5)]
        rows += [
            entered(DOOR_A, "wiped", 20, 26 + i * 2, guild="Bonkers") for i in range(8)
        ]
        self.assertFalse(self.rests(rows, guild="Cave"))

    def test_three_of_ten_cleared_and_ten_deaths_per_run_caps_guild_for_24h(self):
        # Spec: fewer than 1 in 3 of last 10 cleared (3/10 < 1/3) AND >= 10 deaths/run (100/10).
        # Cave started 13h ago (even a clear, so the 12h loss streak does not fire).
        rows = [
            entered(DOOR_A, "cleared", 10, 12.5, guild="Cave", started_hours_ago=13.0),
            *bad_ten(DOOR_A, cleared=2, deaths_each=10, guild="Bonkers", start_h=26)[
                :9
            ],
        ]
        self.assertTrue(self.rests(rows, guild="Cave"))
        # Bonkers has not started in the last 24h (newest start 26.5h ago): allowed its 1 probe.
        self.assertFalse(self.rests(rows, guild="Bonkers"))

    def test_cap_ends_24_hours_after_guild_start(self):
        other_nine = bad_ten(
            DOOR_A, cleared=2, deaths_each=12, guild="Bonkers", start_h=30
        )[:9]
        still_capped = [
            entered(DOOR_A, "cleared", 10, 23.0, guild="Cave", started_hours_ago=23.9),
            *other_nine,
        ]
        expired = [
            entered(DOOR_A, "cleared", 10, 23.0, guild="Cave", started_hours_ago=24.0),
            *other_nine,
        ]
        self.assertTrue(self.rests(still_capped, guild="Cave"))
        self.assertFalse(self.rests(expired, guild="Cave"))

    def test_four_of_ten_cleared_is_not_bad_record(self):
        # 4/10 >= 1/3 -> frees itself even with high deaths per run.
        rows = [
            entered(DOOR_A, "cleared", 15, 12.5, guild="Cave", started_hours_ago=13.0),
            *bad_ten(DOOR_A, cleared=3, deaths_each=15, guild="Bonkers", start_h=26)[
                :9
            ],
        ]
        self.assertFalse(self.rests(rows, guild="Cave"))

    def test_under_ten_deaths_per_run_is_not_bad_record(self):
        # 99 deaths across 10 runs = 9.9 deaths/run < 10 -> not capped.
        rows = [
            entered(DOOR_A, "cleared", 9, 12.5, guild="Cave", started_hours_ago=13.0),
            *bad_ten(DOOR_A, cleared=0, deaths_each=10, guild="Bonkers", start_h=26)[
                :9
            ],
        ]
        self.assertFalse(self.rests(rows, guild="Cave"))

    def test_record_frees_itself_when_newest_ten_improve(self):
        # 10 older terrible runs + 10 newer runs with 4 clears -> last 10 are healthy.
        older_bad = bad_ten(
            DOOR_A, cleared=0, deaths_each=20, guild="Bonkers", start_h=90
        )
        newer_ok = [
            entered(DOOR_A, "cleared", 10, 12.5, guild="Cave", started_hours_ago=13.0),
            *bad_ten(DOOR_A, cleared=3, deaths_each=10, guild="Bonkers", start_h=26)[
                :9
            ],
        ]
        self.assertFalse(self.rests([*older_bad, *newer_ok], guild="Cave"))

    def test_active_run_counts_as_start_within_24h(self):
        # Bonkers has 10 bad ended runs > 24h ago, and Cave currently has an active run inside.
        rows = bad_ten(DOOR_A, cleared=1, deaths_each=15, guild="Bonkers", start_h=30)
        active = [
            {
                "guild": "Cave",
                "keyword": DOOR_A,
                "created_at": NOW - datetime.timedelta(minutes=20),
            }
        ]
        self.assertTrue(self.rests(rows, guild="Cave", active=active))
        self.assertFalse(self.rests(rows, guild="Bonkers", active=active))

    def test_names_no_dungeon_in_code_applies_to_any_keyword(self):
        rows = [
            entered(DOOR_B, "cleared", 10, 12.5, guild="Cave", started_hours_ago=13.0),
            *bad_ten(DOOR_B, cleared=1, deaths_each=12, guild="Bonkers", start_h=26)[
                :9
            ],
        ]
        self.assertTrue(self.rests(rows, guild="Cave", keyword=DOOR_B))

    def test_non_entered_outcomes_do_not_count(self):
        rows = [
            entered(DOOR_A, "cleared", 10, 12.5, guild="Cave", started_hours_ago=13.0),
            *bad_ten(DOOR_A, cleared=0, deaths_each=15, guild="Bonkers", start_h=26)[
                :8
            ],
            entered(DOOR_A, "refused", 0, 20, guild="Bonkers"),
            entered(DOOR_A, "not entered", 0, 21, guild="Bonkers"),
        ]
        # Only 9 entered runs -> not capped.
        self.assertFalse(self.rests(rows, guild="Cave"))


class SocialChoiceAndExemptions(unittest.TestCase):
    """guildsocial.plan_pass passes to next choice, but exempts class quest and attunement."""

    def _capped_rows(self, keyword=DOOR_A):
        return [
            entered(keyword, "cleared", 10, 12.5, guild="Cave", started_hours_ago=13.0),
            *bad_ten(keyword, cleared=1, deaths_each=15, guild="Bonkers", start_h=26)[
                :9
            ],
        ]

    def test_passes_over_bad_record_door_to_next_choice_of_same_members(self):
        posts = asked(self._capped_rows(DOOR_A))
        self.assertEqual([p.target for p in posts], [DOOR_B])
        self.assertIn("24h", posts[0].rested)

    def test_attunement_need_still_gets_bad_record_door(self):
        fragment = gs.Need(
            "Auren",
            gs.ATTUNEMENT_DOOR,
            "Attunement to the Core",
            quest=7848,
            attunement=True,
        )
        needs = {"Auren": [fragment, need("Auren", DOOR_B, gain=6.0)]}
        posts = asked(self._capped_rows(gs.ATTUNEMENT_DOOR), needs=needs)
        self.assertEqual([p.target for p in posts], [gs.ATTUNEMENT_DOOR])

    def test_class_quest_need_via_needs_for_still_gets_bad_record_door(self):
        # Drive through quests_by_name -> needs_for -> plan_pass with QUESTS_SQL-shaped rows,
        # putting an ordinary quest of the same dungeon zone BEFORE the class quest so the
        # loop cannot break on the ordinary quest first.
        scholo_zone = gs.guildrun_zones()[DOOR_A]
        dire_zone = gs.guildrun_zones()[DOOR_B]
        quest_rows = [
            {
                "name": "Auren",
                "quest": 5529,
                "title": "Plagued Hatchlings",
                "zone": scholo_zone,
                "allowable_classes": 0,
            },
            {
                "name": "Auren",
                "quest": 7647,
                "title": "Judgment and Redemption",
                "zone": scholo_zone,
                "allowable_classes": 1 << (ROGUE - 1),
            },
            {
                "name": "Auren",
                "quest": 7488,
                "title": "Lethtendris's Web",
                "zone": dire_zone,
                "allowable_classes": 0,
            },
        ]
        m = mate("Auren", 60, ROGUE)
        by_name = gs.quests_by_name(quest_rows)
        built = gs.needs_for(m, {}, guildrun.doors(), "Alliance", by_name["Auren"])
        self.assertTrue(any(n.keyword == DOOR_A and n.class_quest for n in built))
        posts = asked(self._capped_rows(DOOR_A), mates=[m], needs={"Auren": built})
        self.assertEqual([p.target for p in posts], [DOOR_A])

    def test_ordinary_quest_via_needs_for_does_not_bypass_bad_record_cap(self):
        scholo_zone = gs.guildrun_zones()[DOOR_A]
        dire_zone = gs.guildrun_zones()[DOOR_B]
        quest_rows = [
            {
                "name": "Auren",
                "quest": 5529,
                "title": "Plagued Hatchlings",
                "zone": scholo_zone,
                "allowable_classes": 0,
            },
            {
                "name": "Auren",
                "quest": 7488,
                "title": "Lethtendris's Web",
                "zone": dire_zone,
                "allowable_classes": 0,
            },
        ]
        m = mate("Auren", 60, ROGUE)
        by_name = gs.quests_by_name(quest_rows)
        built = gs.needs_for(m, {}, guildrun.doors(), "Alliance", by_name["Auren"])
        self.assertFalse(any(n.class_quest for n in built))
        posts = asked(self._capped_rows(DOOR_A), mates=[m], needs={"Auren": built})
        self.assertEqual([p.target for p in posts], [DOOR_B])

    def test_seatlift_respects_bad_record_cap(self):
        rows = self._capped_rows(DOOR_A)
        door_runs = guildrun.guild_doors(rows, NOW)
        doors = [d for d in guildrun.doors() if d.keyword in (DOOR_A, DOOR_B)]
        open_doors = seatlift._open_doors(doors, "Cave", "Alliance", door_runs, NOW)
        self.assertEqual([d.keyword for d in open_doors], [DOOR_B])

    def test_member_with_no_other_door_leaves_turn_to_guildmate(self):
        mates = [mate("Auren", 60, ROGUE), mate("Zappy", 58, MAGE)]
        needs = {"Auren": [need("Auren", DOOR_A)], "Zappy": [need("Zappy", DOOR_B)]}
        posts = asked(self._capped_rows(DOOR_A), mates=mates, needs=needs)
        self.assertEqual([(p.asker, p.target) for p in posts], [("Zappy", DOOR_B)])


if __name__ == "__main__":
    unittest.main()
