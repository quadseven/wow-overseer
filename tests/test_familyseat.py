"""A family's tank and healer take guild-run seats while their family is idle (#784).

The operator, 2026-10-10: yes, a family's tank and healer may take guild-run
seats while their own family has no campaign run going; never pulled from a
family campaign or a run in progress, and a family campaign about to start
takes them back. These pin familyseat.py, the social layer's seating of a lent
family member, and the bridge's half: the read, the release and the queue's
hold.
"""

import asyncio
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules
import source_utils

with stub_modules(pymysql=PYMYSQL):
    import familyseat as fs
    import operatorhold
    import guildrun
    import guildsocial as gs
    from test_campaign_queue import FakeWorld, _q, _queue_pass
    from test_guildsocial import (
        HOLY,
        MAGE,
        PRIEST,
        PROTECTION,
        ROGUE,
        WARLOCK,
        WARRIOR,
        ask,
        mate,
        plan,
        yes,
    )
    from test_guildsocial_bridge import _Self, bridge, facts, row

# The Deadmines' bosses stand at 20 (guildrun.carries, #721).
BOSS_DOORS = guildrun.doors(None, {36: 20})


def roster(*rows):
    return [{"name": n, "family": f, "job": j} for n, f, j in rows]


GRUG_IDLE = roster(
    ("Grug", "Grug", "quest"), ("Ugga", "Grug", "quest"), ("Og", "Grug", "craft")
)
ZUG_RUNNING = roster(
    ("Zug", "Zug", "dungeon:shadowfang"), ("Uzza", "Zug", "dungeon:shadowfang")
)


class WhoIsLendable(unittest.TestCase):
    def test_every_member_of_an_idle_family(self):
        self.assertEqual(fs.lendable(GRUG_IDLE + ZUG_RUNNING, set()), {"Ugga", "Og"})

    def test_never_the_head_whom_its_family_follows(self):
        self.assertNotIn("Grug", fs.lendable(GRUG_IDLE, set()))

    def test_never_a_crafter_in_its_craft_window(self):
        # (#2369) The protected crafter lends to nobody while its window
        # stands; the rest of the family still lends, and it lends again
        # once the window ends (an empty `crafting`).
        self.assertEqual(fs.lendable(GRUG_IDLE, set(), crafting={"Og"}), {"Ugga"})
        self.assertEqual(
            fs.lendable(GRUG_IDLE, set(), crafting={"Grug"}),
            {"Ugga", "Og"},
        )
        self.assertEqual(fs.lendable(GRUG_IDLE, set()), {"Ugga", "Og"})

    def test_never_a_family_on_a_campaign_job(self):
        for job in ("dungeon", "dungeon:deadmines", "raid:molten-core", "town run"):
            with self.subTest(job):
                rows = roster(("Grug", "Grug", job), ("Ugga", "Grug", "quest"))
                self.assertEqual(fs.lendable(rows, set()), set())

    def test_never_a_family_with_a_member_inside_a_dungeon(self):
        self.assertEqual(fs.lendable(GRUG_IDLE, {"Og"}), set())

    def test_a_member_inside_with_a_guild_run_does_not_stop_its_family(self):
        self.assertEqual(
            fs.lendable(GRUG_IDLE, {"Ugga"}, in_runs={"Ugga"}), {"Ugga", "Og"}
        )

    def test_inside_reads_the_members_off_the_open_world(self):
        rows = [
            {"name": "Ugga", "level": 39, "class_id": PRIEST, "map_id": 36},
            {"name": "Grug", "level": 43, "class_id": WARRIOR, "map_id": 0},
        ]
        self.assertEqual(fs.inside(rows), {"Ugga"})

    def test_off_says_so(self):
        self.assertFalse(fs.enabled({fs.ENV_SWITCH: "off"}))
        self.assertTrue(fs.enabled({}))


# Grug's roster on 2026-11-12: one healer (Ugga), the job "fish" (an interlude,
# not a campaign job), and an active started queue row (campaign 240).
GRUG_FISH = roster(
    ("Grug", "Grug", "fish"), ("Ugga", "Grug", "fish"), ("Og", "Grug", "fish")
)
UGGA_ONLY_HEALER = {"Grug": {"tank"}, "Ugga": {"healer"}, "Og": set()}
TWO_HEALERS = {"Grug": {"tank"}, "Ugga": {"healer"}, "Og": {"healer"}}


class TheCampaignGuard(unittest.TestCase):
    def test_a_family_with_an_active_started_row_lends_its_only_healer_never(self):
        got = fs.lendable(
            GRUG_FISH, set(), (), campaigns={"Grug"}, seats=UGGA_ONLY_HEALER
        )
        self.assertNotIn("Ugga", got)

    def test_an_active_row_with_no_seat_read_lends_nobody(self):
        self.assertEqual(fs.lendable(GRUG_FISH, set(), (), campaigns={"Grug"}), set())

    def test_a_family_with_no_active_row_still_lends_its_only_healer(self):
        got = fs.lendable(GRUG_FISH, set(), (), campaigns=set(), seats=UGGA_ONLY_HEALER)
        self.assertEqual(got, {"Ugga", "Og"})

    def test_a_second_healer_keeps_the_lend_under_an_active_row(self):
        got = fs.lendable(GRUG_FISH, set(), (), campaigns={"Grug"}, seats=TWO_HEALERS)
        self.assertEqual(got, {"Ugga", "Og"})

    def test_a_second_healer_already_lent_does_not_free_the_first(self):
        got = fs.lendable(
            GRUG_FISH, set(), {"Og"}, campaigns={"Grug"}, seats=TWO_HEALERS
        )
        self.assertNotIn("Ugga", got)

    def test_another_family_is_not_held_by_this_ones_row(self):
        rows = GRUG_FISH + roster(("Zug", "Zug", "fish"), ("Uzza", "Zug", "fish"))
        seats = dict(UGGA_ONLY_HEALER, Zug={"tank"}, Uzza={"healer"})
        got = fs.lendable(rows, set(), (), campaigns={"Grug"}, seats=seats)
        # Og plays no seat; Ugga stays
        self.assertEqual(got, {"Og", "Uzza"})

    def test_the_switch_off_restores_the_old_lend(self):
        self.assertFalse(fs.guard_enabled({fs.ENV_GUARD: "off"}))
        self.assertTrue(fs.guard_enabled({}))
        got = fs.lendable(
            GRUG_FISH,
            set(),
            (),
            campaigns={"Grug"},
            seats=UGGA_ONLY_HEALER,
            guard=False,
        )
        self.assertEqual(got, {"Ugga", "Og"})

    def test_the_campaign_families_read_off_the_queue_rows(self):
        rows = [{"family": "Grug", "keyword": "blackrock-depths"}, {"family": ""}]
        self.assertEqual(fs.campaign_families(rows), {"Grug"})

    def test_the_seats_read_off_the_roster_rows(self):
        rows = [
            row("Ugga", 40, PRIEST, talent_spells=HOLY),
            row("Grug", 43, WARRIOR, talent_spells="12301", has_shield=1),
        ]
        got = fs.seats_played(rows)
        self.assertEqual(got.get("Ugga"), {"healer"})

    def test_a_held_family_lends_nobody(self):
        holds = operatorhold.read([{"family": "Grug", "reason": "by hand", "live": 1}])
        self.assertEqual(fs.lendable(GRUG_IDLE, set(), holds=holds), set())

    def test_the_hold_matches_the_family_without_case(self):
        holds = operatorhold.read([{"family": "GRUG", "reason": "by hand", "live": 1}])
        self.assertEqual(fs.lendable(GRUG_IDLE, set(), holds=holds), set())

    def test_the_every_family_hold_lends_nobody(self):
        holds = operatorhold.read([{"family": "*", "reason": "all by hand", "live": 1}])
        self.assertEqual(
            fs.lendable(GRUG_IDLE + ZUG_RUNNING, set(), holds=holds), set()
        )

    def test_another_familys_hold_does_not_stop_this_lend(self):
        holds = operatorhold.read([{"family": "Zug", "reason": "x", "live": 1}])
        self.assertEqual(fs.lendable(GRUG_IDLE, set(), holds=holds), {"Ugga", "Og"})

    def test_a_lapsed_hold_lends_again(self):
        holds = operatorhold.read([{"family": "Grug", "reason": "x", "live": 0}])
        self.assertEqual(fs.lendable(GRUG_IDLE, set(), holds=holds), {"Ugga", "Og"})

    def test_the_planner_switched_off_holds_every_family(self):
        holds = fs.lend_holds({}, {"CAMPAIGN_PLANNER": "off"})
        self.assertEqual(fs.lendable(GRUG_IDLE, set(), holds=holds), set())

    def test_the_planner_on_adds_no_hold(self):
        self.assertEqual(fs.lend_holds({}, {}), {})

    def test_the_bridge_passes_the_holds_into_the_lend(self):
        body = source_utils.function_source(bridge._fetch_guild_social_facts)
        self.assertIn("familyseat.lend_holds(", body)
        self.assertIn("holds=", body)

    def test_the_lend_reads_the_roster_before_the_hold_query_reuses_the_cursor(self):
        """One cursor holds one result set: the hold read must not eat the roster."""
        sql_seen = []

        class OneResultCursor:
            def __init__(self):
                self.result = []

            def execute(self, sql, params=None):
                sql_seen.append(sql)
                if sql == fs.ROSTER_SQL:
                    self.result = list(GRUG_IDLE)
                else:
                    self.result = []

            def fetchall(self):
                out, self.result = self.result, []
                return out

            def fetchone(self):
                return None

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        cur = OneResultCursor()

        class Conn(OneResultCursor):
            def cursor(self):
                return cur

        quiet = {"rows": [], "in_runs": set()}
        with (
            mock.patch.object(
                bridge, "_fetch_guild_run_facts", return_value=dict(quiet)
            ),
            mock.patch.object(bridge, "_connect", return_value=Conn()),
            mock.patch.object(bridge, "_guild_social_drops", return_value={}),
            mock.patch.object(bridge.guildpug, "enabled", return_value=False),
            mock.patch.object(bridge.familyseat, "enabled", return_value=True),
        ):
            got = bridge._fetch_guild_social_facts(None)
        self.assertIn(operatorhold.SELECT_SQL, sql_seen)
        self.assertEqual(got["lendable"], {"Ugga", "Og"})

    def test_the_bridge_reads_the_rows_into_the_guard(self):
        body = source_utils.function_source(bridge._fetch_guild_social_facts)
        self.assertIn("familyseat.campaign_families(campaigns)", body)
        self.assertIn("familyseat.seats_played(", body)


def ugga(level=24, **kw):
    """A family's Holy priest, in its family's group."""
    kw.setdefault("talent_spells", HOLY)
    kw.setdefault("group_leader", 1062)
    return mate("Ugga", level, PRIEST, **kw)


class TheRelease(unittest.TestCase):
    def test_a_lendable_family_member_in_its_family_group_is_lent(self):
        held = {"Ugga": guildrun.FAMILY_MEMBER}
        out, lent = fs.release(held, [ugga()], {"Ugga"}, set(), set())
        self.assertEqual((out, lent), ({}, {"Ugga"}))

    def test_one_held_for_anything_else_keeps_that_reason(self):
        held = {"Ugga": guildrun.FAMILY_MEMBER}
        out, lent = fs.release(held, [ugga(in_combat=1)], {"Ugga"}, set(), set())
        self.assertEqual((out, lent), ({"Ugga": "in combat"}, set()))
        out, lent = fs.release(held, [ugga()], {"Ugga"}, {"Ugga"}, set())
        self.assertEqual((out, lent), ({"Ugga": "in a guild run"}, set()))

    def test_a_family_with_a_campaign_lends_nobody(self):
        held = {"Ugga": guildrun.FAMILY_MEMBER}
        out, lent = fs.release(held, [ugga()], set(), set(), set())
        self.assertEqual((out, lent), (held, set()))


def four():
    """An asker, a tank and two damage dealers who said yes; no guild healer."""
    return [
        mate("Auren", 20, ROGUE),
        mate("Tanky", 21, WARRIOR, talent_spells=PROTECTION, has_shield=1),
        mate("Zappy", 19, MAGE),
        mate("Locky", 20, WARLOCK),
    ]


def four_yeses():
    return [
        yes(1, 7, "Tanky", "tank"),
        yes(3, 7, "Zappy", "dps"),
        yes(4, 7, "Locky", "dps"),
    ]


class TheSocialLayerSeatsALentMember(unittest.TestCase):
    def test_a_missing_role_abandon_benches_the_lent_member_for_the_window(self):
        run = {
            "outcome": "abandoned",
            "why": "the assigned tank and healer roles were not both alive inside for 300s",
            "bosses_done": 0,
            "members": "Ugga:healer:5:24,Auren:dps:4:20",
        }
        held = {"Ugga": guildrun.FAMILY_MEMBER}
        mates = [ugga()]
        for recent in ([run], []):
            benched = guildrun.family_seat_benched(recent)
            out, lent = fs.release(held, mates, {"Ugga"}, set(), set(), benched)
            if recent:
                self.assertEqual(out["Ugga"], "refused a run just now")
                self.assertEqual(lent, set())
            else:
                self.assertNotIn("Ugga", out)
                self.assertEqual(lent, {"Ugga"})

    def test_a_lent_healer_answers_for_the_healer_seat(self):
        out = plan(
            four() + [ugga()],
            asks=[ask(7, "Auren")],
            answers=four_yeses(),
            lent={"Ugga"},
        )
        self.assertEqual(
            [(r.member, r.role) for r in out.replies], [("Ugga", "healer")]
        )

    def test_without_the_loan_a_family_member_says_nothing(self):
        out = plan(
            four() + [ugga()],
            asks=[ask(7, "Auren")],
            answers=four_yeses(),
            held={"Ugga": guildrun.FAMILY_MEMBER},
        )
        self.assertEqual(out.replies, ())

    def test_a_lent_member_never_takes_a_damage_seat(self):
        answers = [
            yes(1, 7, "Tanky", "tank"),
            yes(2, 7, "Healy", "healer"),
            yes(3, 7, "Zappy", "dps"),
        ]
        mates = four()[:3] + [mate("Healy", 20, PRIEST, talent_spells=HOLY), ugga()]
        out = plan(mates, asks=[ask(7, "Auren")], answers=answers, lent={"Ugga"})
        self.assertNotIn("Ugga", [r.member for r in out.replies])

    def test_a_lent_member_never_asks(self):
        need = gs.Need(
            member="Ugga",
            keyword="deadmines",
            item="Cape",
            entry=5193,
            gain=12.0,
            slot="cloak",
        )
        out = plan([ugga()], needs={"Ugga": [need]}, lent={"Ugga"})
        self.assertEqual(out.posts, ())

    def test_under_the_bosses_level_a_lent_healer_does_not_answer(self):
        out = gs.plan_pass(
            four() + [ugga(level=19)],
            {},
            [ask(7, "Auren")],
            four_yeses(),
            {},
            BOSS_DOORS,
            {},
            ask(7, "Auren").created_at,
            room=2,
            can_form=True,
            lent={"Ugga"},
        )
        self.assertEqual(out.replies, ())

    def test_the_group_forms_with_the_lent_healer(self):
        answers = four_yeses() + [yes(9, 7, "Ugga", "healer")]
        out = plan(
            four() + [ugga()], asks=[ask(7, "Auren")], answers=answers, lent={"Ugga"}
        )
        self.assertIsNotNone(out.form)
        self.assertEqual(out.form.composition.healer.name, "Ugga")
        self.assertEqual(out.form.pugs, ())


def short_a_healer(lendable):
    """The bridge's facts: Auren's Deadmines ask with a tank and two damage
    dealers, no guild healer free, and Ugga of Grug's family in its family's
    group."""
    out = facts()
    out["rows"] = [r for r in out["rows"] if r["name"] != "Healy"] + [
        row("Ugga", 24, PRIEST, talent_spells=HOLY, group_leader=1062)
    ]
    out["answers"] = [a for a in out["answers"] if a.member != "Healy"]
    out["family"] = {"Ugga", "Grug"}
    out["lendable"] = set(lendable)
    return out


class TheBridgeHalf(unittest.TestCase):
    def social_once(self, lendable):
        written = []
        stubs = {
            "_guild_run_gate": lambda: {"uptime": 99999, "latest": []},
            "_guild_runs_in_flight": lambda: 0,
            "_fetch_guild_social_facts": lambda bounds: short_a_healer(lendable),
            "_write_guild_social": lambda social: written.append(social) or 0,
            "_guild_social_names": lambda: set(),
        }
        with (
            mock.patch.multiple(bridge, **stubs),
            mock.patch.dict(bridge.os.environ, {"GUILD_PUGS": "off"}),
        ):
            asyncio.run(bridge.Bridge._guild_social_once(_Self()))
        return [(r.member, r.role) for r in written[0].replies]

    def test_an_idle_familys_healer_answers_the_guild_ask(self):
        self.assertIn(("Ugga", "healer"), self.social_once({"Ugga", "Grug"}))

    def test_a_family_with_a_campaign_lends_nobody(self):
        self.assertNotIn("Ugga", [m for m, _r in self.social_once(set())])

    def test_the_facts_read_who_is_lendable(self):
        body = source_utils.function_source(bridge._fetch_guild_social_facts)
        self.assertIn("familyseat.ROSTER_SQL", body)
        self.assertIn('"lendable": lendable', body)

    def test_the_queue_waits_for_a_member_out_in_a_guild_run(self):
        this = _Self()
        fam = {"names": ["Grug", "Ugga", "Og"]}
        with mock.patch.object(
            bridge, "_guild_run_members_out", lambda: {"Ugga", "Mok"}
        ):
            held = asyncio.run(bridge.Bridge._family_lent_hold(this, "Grug", fam))
        self.assertTrue(held)
        with mock.patch.object(bridge, "_guild_run_members_out", lambda: {"Mok"}):
            held = asyncio.run(bridge.Bridge._family_lent_hold(this, "Grug", fam))
        self.assertFalse(held)
        self.assertNotIn("Grug", bridge._LENT_HOLD_SAID)

    def test_off_the_queue_holds_nobody(self):
        this = _Self()
        fam = {"names": ["Ugga"]}
        with (
            mock.patch.dict(bridge.os.environ, {fs.ENV_SWITCH: "off"}),
            mock.patch.object(bridge, "_guild_run_members_out", lambda: {"Ugga"}),
        ):
            held = asyncio.run(bridge.Bridge._family_lent_hold(this, "Grug", fam))
        self.assertFalse(held)

    def test_the_hold_comes_before_the_step(self):
        body = source_utils.function_source(bridge.Bridge._campaign_queue_family_once)
        self.assertLess(
            body.index('"_family_lent_hold"'), body.index("campaignqueue.step(")
        )


def lent_hold(answer):
    async def hold(key, fam):
        return answer

    return hold


class TheQueueStepWaits(unittest.TestCase):
    def test_a_held_family_is_not_sent_into_its_campaign(self):
        world = FakeWorld([_q(1, "ragefire", 50, "queued", 0)])
        _queue_pass(world, _family_lent_hold=lent_hold(True))
        self.assertNotEqual("dungeon:ragefire", world.row("Zug")["job"])

    def test_an_unheld_family_starts_it(self):
        world = FakeWorld([_q(1, "ragefire", 50, "queued", 0)])
        _queue_pass(world, _family_lent_hold=lent_hold(False))
        self.assertEqual("dungeon:ragefire", world.row("Zug")["job"])


if __name__ == "__main__":
    unittest.main()
