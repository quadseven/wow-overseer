"""Guild work orders: requests, assignments, cooldowns.

Pure unit tests against synthetic Members and WorkOrders, the same seam as
tests/test_guildshare.py: this suite proves the DECISION is right for the
inputs given. Bridge wiring tests separately prove persistent store reads,
assignment writes and error handling. No worldserver verb is involved.

WHAT THE FIXTURES CARRY. The professions and skill ids come from goals.SKILL_IDS,
the same table the module reads: alchemy 171, herbalism 182, tailoring 197,
enchanting 333. The ticket's own examples appear by name - 96 Greater Fire
Protection Potion, Firebloom in Searing Gorge, Mooncloth, Arcanite - so a rule
that passes here has been checked against a real shape rather than a convenient
one.
"""

import asyncio
import contextlib
import pathlib
import unittest
from unittest import mock

import goals
import guildshare
import raidsupply
import workorders

ALCHEMY = goals.SKILL_IDS["alchemy"]
HERBALISM = goals.SKILL_IDS["herbalism"]
TAILORING = goals.SKILL_IDS["tailoring"]


def _member(name, level=40, skills=None, online=True, cooldowns=None):
    return workorders.WorkMember(
        name=name,
        level=level,
        online=online,
        skills=skills or {},
        cooldowns=cooldowns or {},
    )


# The night's fire potion line, 12 short: what the raid supply pass hands over.
_FIRE_LINE = raidsupply.Line(
    raidsupply.GREATER_FIRE_PROTECTION,
    "Greater Fire Protection Potion",
    12,
    0,
    raidsupply.BUY,
    "",
)


def _order(
    kind,
    item,
    quantity=0,
    zone="",
    requested_by="the guild",
    status=workorders.REQUESTED,
    assigned_to="",
):
    return workorders.WorkOrder(
        kind=kind,
        item=item,
        quantity=quantity,
        zone=zone,
        requested_by=requested_by,
        status=status,
        assigned_to=assigned_to,
    )


class CanTakeTest(unittest.TestCase):
    """A member can take only what it holds, and only while online."""

    def test_online_alchemist_takes_a_consumable_request(self):
        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 96)
        member = _member("Ugga", skills={ALCHEMY: 200})
        self.assertEqual(workorders.can_take(member, order), "Ugga holds alchemy")

    def test_offline_crafter_is_not_a_taker(self):
        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion")
        member = _member("Ugga", skills={ALCHEMY: 200}, online=False)
        self.assertEqual(workorders.can_take(member, order), "")

    def test_member_without_the_craft_cannot_take(self):
        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion")
        member = _member("Grug", skills={HERBALISM: 200})
        self.assertEqual(workorders.can_take(member, order), "")

    def test_malformed_skill_value_is_not_treated_as_no_profession(self):
        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion")
        member = _member("Ugga", skills={ALCHEMY: "unknown"})
        with self.assertRaises(ValueError):
            workorders.can_take(member, order)

    def test_an_item_no_craft_names_is_refused_not_guessed(self):
        order = _order(workorders.CONSUMABLE, "Mystery Tonic")
        member = _member("Ugga", skills={ALCHEMY: 200})
        self.assertEqual(workorders.can_take(member, order), "")

    def test_online_herbalist_takes_a_farming_assignment(self):
        order = _order(workorders.FARMING, "Firebloom", zone="Searing Gorge")
        member = _member("Bork", skills={HERBALISM: 200})
        self.assertEqual(workorders.can_take(member, order), "Bork holds herbalism")

    def test_a_miner_cannot_farm_an_herb(self):
        order = _order(workorders.FARMING, "Firebloom", zone="Searing Gorge")
        member = _member("Grug", skills={goals.SKILL_IDS["mining"]: 200})
        self.assertEqual(workorders.can_take(member, order), "")

    def test_a_farming_item_no_trade_names_is_refused(self):
        order = _order(workorders.FARMING, "Unknown Weed", zone="Nowhere")
        member = _member("Bork", skills={HERBALISM: 200})
        self.assertEqual(workorders.can_take(member, order), "")

    def test_a_tailor_takes_the_mooncloth_cooldown(self):
        order = _order(workorders.COOLDOWN, "Mooncloth")
        member = _member("Og", skills={TAILORING: 300})
        self.assertEqual(workorders.can_take(member, order), "Og holds tailoring")

    def test_an_alchemist_takes_the_arcanite_cooldown(self):
        order = _order(workorders.COOLDOWN, "Arcanite")
        member = _member("Grog", skills={ALCHEMY: 300})
        self.assertEqual(workorders.can_take(member, order), "Grog holds alchemy")

    def test_a_cooldown_no_profession_names_is_refused(self):
        order = _order(workorders.COOLDOWN, "Unknown Cooldown")
        member = _member("Og", skills={TAILORING: 300})
        self.assertEqual(workorders.can_take(member, order), "")


class PlanAssignsTest(unittest.TestCase):
    """The plan places each open order with a taker who can do it."""

    def test_a_consumable_goes_to_the_online_crafter(self):
        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 96)
        plan = workorders.plan([order], [_member("Ugga", skills={ALCHEMY: 200})])
        self.assertEqual(len(plan.assignments), 1)
        self.assertEqual(plan.assignments[0].taker, "Ugga")
        self.assertEqual(
            plan.assignments[0].order.item, "Greater Fire Protection Potion"
        )
        self.assertEqual(plan.assignments[0].order.status, workorders.ASSIGNED)
        self.assertEqual(plan.assignments[0].order.assigned_to, "Ugga")

    def test_the_stand_in_potion_order_goes_to_the_online_alchemist(self):
        # The raid supply asks for the stand-in while no guild crafter knows
        # the Greater recipe (#486): the order needs the same trade the
        # Greater's does, or no taker could ever be found for it.
        order = _order(workorders.CONSUMABLE, "Fire Protection Potion", 96)
        plan = workorders.plan([order], [_member("Ugga", skills={ALCHEMY: 200})])
        self.assertEqual(len(plan.assignments), 1)
        self.assertEqual(plan.assignments[0].taker, "Ugga")
        self.assertEqual(plan.assignments[0].order.item, "Fire Protection Potion")
        self.assertEqual(plan.assignments[0].order.status, workorders.ASSIGNED)

    def test_only_the_assignee_can_complete_an_order(self):
        order = _order(
            workorders.COOLDOWN,
            "Mooncloth",
            status=workorders.ASSIGNED,
            assigned_to="Og",
        )
        self.assertEqual(workorders.complete(order, "Bork"), order)
        self.assertEqual(workorders.complete(order, "Og").status, workorders.COMPLETE)

    def test_an_order_not_yet_assigned_cannot_be_completed(self):
        # The status gate on its own: the reporter matches assigned_to, but
        # the order is still requested, so the report changes nothing.
        order = _order(
            workorders.COOLDOWN,
            "Mooncloth",
            status=workorders.REQUESTED,
            assigned_to="Og",
        )
        self.assertEqual(workorders.complete(order, "Og"), order)

    def test_a_completed_order_stays_complete(self):
        order = _order(
            workorders.COOLDOWN,
            "Mooncloth",
            status=workorders.COMPLETE,
            assigned_to="Og",
        )
        self.assertEqual(workorders.complete(order, "Og"), order)

    def test_the_full_life_of_an_order(self):
        # requested -> assigned (by plan) -> complete (by its assignee).
        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 96)
        plan = workorders.plan([order], [_member("Ugga", skills={ALCHEMY: 290})])
        assigned = plan.assignments[0].order
        self.assertEqual(assigned.status, workorders.ASSIGNED)
        done = workorders.complete(assigned, "Ugga")
        self.assertEqual(done.status, workorders.COMPLETE)
        self.assertEqual(done.assigned_to, "Ugga")
        self.assertEqual(done.quantity, 96)

    def test_a_farming_assignment_goes_to_the_online_gatherer(self):
        order = _order(workorders.FARMING, "Firebloom", zone="Searing Gorge")
        plan = workorders.plan([order], [_member("Bork", skills={HERBALISM: 200})])
        self.assertEqual(len(plan.assignments), 1)
        self.assertEqual(plan.assignments[0].taker, "Bork")

    def test_a_cooldown_goes_to_the_profession_holder(self):
        order = _order(workorders.COOLDOWN, "Mooncloth")
        plan = workorders.plan([order], [_member("Og", skills={TAILORING: 300})])
        self.assertEqual(len(plan.assignments), 1)
        self.assertEqual(plan.assignments[0].taker, "Og")

    def test_one_order_per_member_per_cycle(self):
        # Two consumables, one alchemist: only one is placed, the other notes
        # that every taker already has an order.
        orders = [
            _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 48),
            _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 48),
        ]
        plan = workorders.plan(orders, [_member("Ugga", skills={ALCHEMY: 200})])
        self.assertEqual(len(plan.assignments), 1)
        self.assertIn("already has an order this pass", plan.notes[0])

    def test_lowest_level_first_among_qualifiers(self):
        # Two herbalists, one low level and one capped: the low level takes it.
        order = _order(workorders.FARMING, "Firebloom", zone="Searing Gorge")
        members = [
            _member("Bork", level=50, skills={HERBALISM: 200}),
            _member("Navnah", level=20, skills={HERBALISM: 145}),
        ]
        plan = workorders.plan([order], members)
        self.assertEqual(plan.assignments[0].taker, "Navnah")

    def test_an_order_already_complete_is_skipped(self):
        order = _order(
            workorders.CONSUMABLE,
            "Greater Fire Protection Potion",
            status=workorders.COMPLETE,
        )
        plan = workorders.plan([order], [_member("Ugga", skills={ALCHEMY: 200})])
        self.assertEqual(plan.assignments, ())
        self.assertEqual(plan.notes, ())


class PlanNoTakerTest(unittest.TestCase):
    """An order with no taker stays requested and says why."""

    def test_nobody_online_plans_nothing_and_says_why(self):
        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 96)
        plan = workorders.plan(
            [order], [_member("Ugga", skills={ALCHEMY: 200}, online=False)]
        )
        self.assertEqual(plan.assignments, ())
        self.assertEqual(
            plan.notes,
            (
                "nobody online holds alchemy, so Greater Fire Protection Potion stays unassigned",
            ),
        )
        self.assertEqual(
            workorders.headline(plan),
            "1 open order and nobody who can take them now",
        )

    def test_an_unknown_item_nobody_can_make_says_so(self):
        order = _order(workorders.CONSUMABLE, "Mystery Tonic")
        plan = workorders.plan([order], [_member("Ugga", skills={ALCHEMY: 200})])
        self.assertEqual(plan.assignments, ())
        self.assertEqual(len(plan.notes), 1)
        self.assertIn("no craft or trade this guild knows", plan.notes[0])

    def test_offline_only_members_are_not_takers(self):
        order = _order(workorders.FARMING, "Firebloom", zone="Searing Gorge")
        plan = workorders.plan(
            [order], [_member("Bork", skills={HERBALISM: 200}, online=False)]
        )
        self.assertEqual(plan.assignments, ())
        self.assertEqual(len(plan.notes), 1)

    def test_a_member_holding_nothing_matches_nothing(self):
        order = _order(workorders.COOLDOWN, "Mooncloth")
        plan = workorders.plan([order], [_member("Grug", skills={})])
        self.assertEqual(plan.assignments, ())
        self.assertEqual(len(plan.notes), 1)

    def test_deterministic_across_runs(self):
        order = _order(workorders.FARMING, "Firebloom", zone="Searing Gorge")
        members = [
            _member("Bork", level=40, skills={HERBALISM: 200}),
            _member("Navnah", level=40, skills={HERBALISM: 200}),
        ]
        first = workorders.plan([order], members)
        second = workorders.plan([order], list(reversed(members)))
        self.assertEqual(first.assignments[0].taker, second.assignments[0].taker)


class CooldownTest(unittest.TestCase):
    """A cooldown goes only to a holder whose own cooldown is ready."""

    def test_a_tailor_on_cooldown_is_not_a_taker(self):
        order = _order(workorders.COOLDOWN, "Mooncloth")
        member = _member("Og", skills={TAILORING: 300}, cooldowns={"mooncloth": 600})
        self.assertEqual(workorders.can_take(member, order), "")

    def test_the_ready_tailor_takes_it_over_a_lower_level_one_on_cooldown(self):
        order = _order(workorders.COOLDOWN, "Mooncloth")
        members = [
            _member(
                "Og", level=20, skills={TAILORING: 250}, cooldowns={"mooncloth": 600}
            ),
            _member("Ugga", level=60, skills={TAILORING: 300}),
        ]
        plan = workorders.plan([order], members)
        self.assertEqual(plan.assignments[0].taker, "Ugga")

    def test_every_holder_on_cooldown_names_the_soonest(self):
        order = _order(workorders.COOLDOWN, "Arcanite")
        members = [
            _member("Grog", skills={ALCHEMY: 300}, cooldowns={"arcanite": 7200}),
            _member("Ugga", skills={ALCHEMY: 300}, cooldowns={"arcanite": 3000}),
        ]
        plan = workorders.plan([order], members)
        self.assertEqual(plan.assignments, ())
        self.assertEqual(
            plan.notes,
            ("every alchemy holder is on the Arcanite cooldown; Ugga is ready in 1h",),
        )

    def test_a_cooldown_on_another_item_does_not_block(self):
        order = _order(workorders.COOLDOWN, "Arcanite")
        member = _member("Grog", skills={ALCHEMY: 300}, cooldowns={"mooncloth": 9000})
        self.assertEqual(workorders.can_take(member, order), "Grog holds alchemy")

    def test_cooldowns_do_not_gate_a_consumable(self):
        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 8)
        member = _member("Grog", skills={ALCHEMY: 300}, cooldowns={"arcanite": 9000})
        self.assertEqual(workorders.can_take(member, order), "Grog holds alchemy")


class SaidLinesTest(unittest.TestCase):
    """What each taker says out loud."""

    def test_a_consumable_assignment_says_what_is_needed(self):
        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 96)
        plan = workorders.plan([order], [_member("Ugga", skills={ALCHEMY: 200})])
        self.assertEqual(
            workorders.lines(plan),
            ["Ugga: the guild needs 96 Greater Fire Protection Potion"],
        )

    def test_a_farming_assignment_says_zone_and_item(self):
        order = _order(workorders.FARMING, "Firebloom", zone="Searing Gorge")
        plan = workorders.plan([order], [_member("Bork", skills={HERBALISM: 200})])
        self.assertEqual(
            workorders.lines(plan),
            ["Bork: the guild wants Firebloom from Searing Gorge"],
        )

    def test_a_cooldown_assignment_says_the_cooldown(self):
        order = _order(workorders.COOLDOWN, "Mooncloth")
        plan = workorders.plan([order], [_member("Og", skills={TAILORING: 300})])
        self.assertEqual(
            workorders.lines(plan),
            ["Og: the Mooncloth cooldown is mine to spend"],
        )


class HeadlineTest(unittest.TestCase):
    """The one line over the plan."""

    def test_no_orders_says_so(self):
        self.assertEqual(
            workorders.headline(workorders.WorkOrderPlan()),
            "no open work orders this pass",
        )

    def test_placed_orders_name_the_takers(self):
        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 96)
        plan = workorders.plan([order], [_member("Ugga", skills={ALCHEMY: 200})])
        self.assertEqual(
            workorders.headline(plan),
            "1 work order going out to 1 member: Ugga",
        )

    def test_multiple_orders_use_the_plural(self):
        orders = [
            _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 48),
            _order(workorders.FARMING, "Firebloom", zone="Searing Gorge"),
        ]
        plan = workorders.plan(
            orders,
            [
                _member("Ugga", skills={ALCHEMY: 200}),
                _member("Bork", skills={HERBALISM: 200}),
            ],
        )
        self.assertEqual(
            workorders.headline(plan),
            "2 work orders going out to 2 members: Bork, Ugga",
        )


class RosterTest(unittest.TestCase):
    """The bridge's guild roster becomes WorkMembers unchanged."""

    def test_a_guildshare_member_carries_name_level_online_and_skills(self):
        roster = [
            guildshare.Member(
                name="Og", level=58, skills={TAILORING: 300}, online=True
            ),
            guildshare.Member(name="Bork", level=12, skills=None, online=False),
        ]
        self.assertEqual(
            workorders.members_from_roster(roster),
            [
                workorders.WorkMember("Og", 58, True, {TAILORING: 300}),
                workorders.WorkMember("Bork", 12, False, {}),
            ],
        )

    def test_the_standing_orders_are_the_two_cooldowns(self):
        self.assertEqual(
            [(o.kind, o.item) for o in workorders.STANDING_ORDERS],
            [
                (workorders.COOLDOWN, "Mooncloth"),
                (workorders.COOLDOWN, "Arcanite"),
            ],
        )


class BridgeWiringTest(unittest.TestCase):
    """The bridge plans persistent orders alongside the standing orders."""

    def test_raid_shortfall_is_requested_and_assignee_can_report(self):
        from test_guildsocial_bridge import bridge

        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 12)
        with (
            mock.patch.object(bridge, "_connect", _store_connection()),
            mock.patch.object(
                bridge.raidsupply, "fire_potion_orders", return_value=[order]
            ),
            mock.patch.object(bridge.workorderstore, "request") as request,
        ):
            bridge._request_fire_potion_order([_FIRE_LINE])
        request.assert_called_once()
        self.assertEqual(request.call_args.args[1], order)

    def test_a_fire_potion_store_outage_is_logged_and_the_pass_goes_on(self):
        from test_guildsocial_bridge import bridge

        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 12)
        with (
            mock.patch.object(bridge, "_connect", _store_connection()),
            mock.patch.object(
                bridge.raidsupply, "fire_potion_orders", return_value=[order]
            ),
            mock.patch.object(
                bridge.workorderstore,
                "request",
                side_effect=bridge.pymysql.err.MySQLError("store unavailable"),
            ),
            self.assertLogs(bridge.log, "ERROR") as seen,
        ):
            bridge._request_fire_potion_order([_FIRE_LINE])
        self.assertIn(
            "workorders: fire potion shortfall could not be stored",
            seen.records[0].getMessage(),
        )

    def test_a_fire_potion_request_defect_is_not_reported_as_a_store_failure(self):
        from test_guildsocial_bridge import bridge

        order = _order(workorders.CONSUMABLE, "Greater Fire Protection Potion", 12)
        with (
            mock.patch.object(bridge, "_connect", _store_connection()),
            mock.patch.object(
                bridge.raidsupply, "fire_potion_orders", return_value=[order]
            ),
            mock.patch.object(
                bridge.workorderstore, "request", side_effect=ValueError("bad order")
            ),
            self.assertRaises(ValueError),
        ):
            bridge._request_fire_potion_order([_FIRE_LINE])

    def test_the_bridge_plans_stored_orders_and_saves_assignments(self):
        from test_guildsocial_bridge import bridge

        roster = [
            guildshare.Member(name="Ugga", level=58, skills={ALCHEMY: 200}, online=True)
        ]
        stored = _order(
            workorders.CONSUMABLE,
            "Greater Fire Protection Potion",
            12,
            status=workorders.REQUESTED,
        )
        planned = workorders.WorkOrderPlan(
            assignments=(workorders.WorkAssignment(stored, "Ugga"),), notes=()
        )
        cursor = mock.Mock()
        cursor.__enter__ = mock.Mock(return_value=cursor)
        cursor.__exit__ = mock.Mock(return_value=False)
        conn = mock.Mock()
        conn.__enter__ = mock.Mock(return_value=conn)
        conn.__exit__ = mock.Mock(return_value=False)
        conn.cursor.return_value = cursor
        with (
            mock.patch.object(bridge, "_connect", return_value=conn),
            mock.patch.object(
                bridge.workorderstore, "open_orders", return_value=[stored]
            ) as read,
            mock.patch.object(
                bridge.workorderstore, "save_plan", return_value=1
            ) as save,
            mock.patch.object(bridge.workorders, "plan", return_value=planned) as plan,
        ):
            bridge._log_work_orders(roster)
        read.assert_called_once_with(cursor)
        plan.assert_called_once()
        self.assertEqual(plan.call_args.args[0][0], stored)
        save.assert_called_once_with(cursor, planned)

    def test_store_read_failure_is_logged_and_does_not_escape(self):
        from test_guildsocial_bridge import bridge

        conn = mock.Mock()
        conn.__enter__ = mock.Mock(return_value=conn)
        conn.__exit__ = mock.Mock(return_value=False)
        cursor = mock.Mock()
        cursor.__enter__ = mock.Mock(return_value=cursor)
        cursor.__exit__ = mock.Mock(return_value=False)
        conn.cursor.return_value = cursor
        with (
            mock.patch.object(bridge, "_connect", return_value=conn),
            mock.patch.object(
                bridge.workorderstore,
                "open_orders",
                side_effect=bridge.pymysql.err.MySQLError("store unavailable"),
            ),
            self.assertLogs(bridge.log, "ERROR") as seen,
        ):
            bridge._log_work_orders([])
        self.assertIn(
            "workorders: planning or store read/write failed",
            seen.records[0].getMessage(),
        )

    def test_a_planner_defect_is_not_reported_as_a_store_failure(self):
        from test_guildsocial_bridge import bridge

        with (
            mock.patch.object(bridge, "_connect", _store_connection()),
            mock.patch.object(bridge.workorderstore, "open_orders", return_value=[]),
            mock.patch.object(
                bridge.workorders, "plan", side_effect=ValueError("bad skill")
            ),
            self.assertRaises(ValueError),
        ):
            bridge._log_work_orders([])

    def test_the_bridge_logs_who_takes_each_standing_order(self):
        from test_guildsocial_bridge import bridge

        roster = [
            guildshare.Member(
                name="Og", level=58, skills={TAILORING: 300}, online=True
            ),
        ]
        with (
            mock.patch.object(bridge, "_connect", _store_connection()),
            mock.patch.object(bridge.workorderstore, "open_orders", return_value=[]),
            mock.patch.object(bridge.workorderstore, "save_plan", return_value=0),
            self.assertLogs(bridge.log, "INFO") as seen,
        ):
            bridge._log_work_orders(roster)
        said = [r.getMessage() for r in seen.records]
        self.assertEqual(
            said,
            [
                "workorders: 1 work order going out to 1 member: Og",
                "workorders: Og: the Mooncloth cooldown is mine to spend",
                "workorders: nobody online holds alchemy, so Arcanite stays unassigned",
            ],
        )

    def test_the_guild_surplus_pass_calls_it_with_its_roster(self):
        source = (
            pathlib.Path(__file__).resolve().parent.parent / "bridge.py"
        ).read_text(encoding="utf-8")
        start = source.index("    async def _guild_share_once(")
        end = source.index("    async def _write_guild_gifts(")
        self.assertIn("asyncio.to_thread(_log_work_orders, roster)", source[start:end])

    def test_a_raising_work_order_plan_still_lets_the_gifts_go_out(self):
        from test_guildsocial_bridge import bridge

        gift = object()
        share = mock.Mock(gifts=[gift], notes=(), blocked=())
        written = []

        class _Self:
            async def _mid_run(self, names):
                return False

            async def _guild_gear_share_once(self, names, roster):
                return None

            async def _guild_route_once(self, names, roster):
                return None

            async def _write_guild_gifts(self, gifts, cohort=None):
                written.append(list(gifts))

        roster = [
            guildshare.Member(name="Og", level=58, skills={}, online=True),
            guildshare.Member(name="Ugga", level=58, skills={}, online=True),
        ]
        with (
            _share_pass_stubs(bridge, roster, share),
            self.assertLogs(bridge.log, "ERROR") as seen,
        ):
            asyncio.run(bridge.Bridge._guild_share_once(_Self()))
        self.assertEqual(written, [[gift]])
        self.assertTrue(
            any("work order plan failed" in r.getMessage() for r in seen.records)
        )


def _share_pass_stubs(bridge, roster, share):
    """Stub the guild pass reads and make the work order plan raise."""
    stack = contextlib.ExitStack()
    for name, value in (
        ("_protected_guids", lambda: {1: "Og"}),
        ("_fetch_guild_roster", lambda names: roster),
        ("_fetch_guild_surplus", lambda names: []),
        ("_fetch_standing_crafts", lambda names: {}),
        ("_give_attempts", lambda hours: []),
    ):
        stack.enter_context(mock.patch.object(bridge, name, value))
    stack.enter_context(mock.patch.object(bridge, "_connect", _store_connection()))
    stack.enter_context(
        mock.patch.object(bridge.workorderstore, "open_orders", return_value=[])
    )
    stack.enter_context(
        mock.patch.object(bridge.workorderstore, "save_plan", return_value=0)
    )
    stack.enter_context(
        mock.patch.object(bridge.guildshare, "plan", lambda *a, **k: share)
    )
    stack.enter_context(
        mock.patch.object(bridge.guildshare, "headline", lambda share: "stub")
    )
    stack.enter_context(
        mock.patch.object(
            bridge.workorders, "plan", mock.Mock(side_effect=RuntimeError("boom"))
        )
    )
    return stack


def _store_connection():
    cursor = mock.MagicMock()
    conn = mock.MagicMock()
    conn.cursor.return_value = cursor
    return conn


if __name__ == "__main__":
    unittest.main()
