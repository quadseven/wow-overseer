"""A death looper with a guildmate in reach is asked for in guild chat (#2277).

WHY THIS EXISTS. The death-loop pool never drains: the escape step works per
member, and a looper who escapes alone returns to the same content at the
same strength and loops again. Slice 1 of the help route named the offer in
the escape's log line; slice 2 piece 1 taught the ask table the deathloop
kind. This piece is the planner at the bridge social pass: for a looper the
planning pass already flagged, when guildjobs.loop_mates finds a guildmate
in reach, it posts one ask of the deathloop kind (target naming the loop
place, reason naming that mate, one helper wanted), under the same caps and
cooldown the class quest asks use, so a repeated pass cannot spam the guild.
"""

import datetime
import pathlib
import unittest
from unittest import mock

import deathask
import deathloop
import guildsocial as gs
from test_guildsocial import NOW, mate
from test_guildsocial_bridge import bridge

HILLSBRAD = 267
NEAR = (-711.0, -515.0)


def loop_of(name="Looper", level=26):
    return deathloop.Loop(
        name=name,
        zone=HILLSBRAD,
        map_id=0,
        deaths=7,
        killer="Hillsbrad Farmer",
        level=level,
        first_age=3000,
        last_age=120,
    )


def ask(id_, asker, **kw):
    row = {
        "id": id_,
        "guild": "Cave",
        "asker": asker,
        "kind": "deathloop",
        "target": "deathloop:%d" % HILLSBRAD,
        "target_label": "Hillsbrad Foothills",
        "roles_needed": "dps",
        "reason": "",
        "said": "",
        "created_at": NOW - datetime.timedelta(minutes=2),
        "expires_at": NOW + datetime.timedelta(minutes=8),
        "state": "open",
        "run_id": None,
    }
    row.update(kw)
    return gs.ask_from_row(row)


def looper_and_mate():
    return mate("Looper", 26, 1, at=NEAR, zone_id=HILLSBRAD), mate(
        "Helper", 28, 2, at=NEAR, zone_id=HILLSBRAD
    )


class DeathLoopAsks(unittest.TestCase):
    def test_a_looper_with_a_mate_in_reach_gets_one_deathloop_post(self):
        looper, helper = looper_and_mate()
        found = deathask.plan_pass({"Looper": loop_of()}, [looper, helper], [], NOW)
        self.assertEqual(len(found.posts), 1)
        post = found.posts[0]
        self.assertEqual(post.kind, gs.KIND_DEATHLOOP)
        self.assertEqual(post.asker, "Looper")
        self.assertEqual(post.guild, "Cave")
        self.assertIn("Hillsbrad", post.target_label)
        self.assertIn("Helper", post.reason)
        self.assertIn("Hillsbrad", post.said)
        self.assertEqual(post.roles_needed, "dps")

    def test_a_looper_with_no_mate_in_reach_gets_no_post(self):
        looper, _helper = looper_and_mate()
        far = mate("Distant", 28, 2, at=(90000.0, 90000.0), zone_id=HILLSBRAD)
        found = deathask.plan_pass({"Looper": loop_of()}, [looper, far], [], NOW)
        self.assertEqual(found.posts, ())

    def test_a_recent_closed_deathloop_ask_suppresses_a_repeat(self):
        looper, helper = looper_and_mate()
        closed = ask(
            7,
            "Looper",
            state="expired",
            created_at=NOW - datetime.timedelta(minutes=5),
        )
        found = deathask.plan_pass(
            {"Looper": loop_of()}, [looper, helper], [closed], NOW
        )
        self.assertEqual(found.posts, ())

    def test_a_live_deathloop_ask_suppresses_a_second_post(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        found = deathask.plan_pass({"Looper": loop_of()}, [looper, helper], [live], NOW)
        self.assertEqual(found.posts, ())

    def test_an_old_closed_ask_does_not_suppress_a_new_one(self):
        looper, helper = looper_and_mate()
        old = ask(
            11,
            "Looper",
            state="expired",
            created_at=NOW - datetime.timedelta(hours=3),
        )
        found = deathask.plan_pass({"Looper": loop_of()}, [looper, helper], [old], NOW)
        self.assertEqual(len(found.posts), 1)

    def test_an_open_ask_past_its_expiry_is_expired(self):
        looper, helper = looper_and_mate()
        stale = ask(9, "Looper", expires_at=NOW - datetime.timedelta(minutes=1))
        found = deathask.plan_pass(
            {"Looper": loop_of()}, [looper, helper], [stale], NOW
        )
        self.assertEqual(found.expire, ((9, "Looper", ""),))
        self.assertEqual(found.posts, ())

    def test_a_live_ask_not_past_its_expiry_is_not_expired(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        found = deathask.plan_pass({"Looper": loop_of()}, [looper, helper], [live], NOW)
        self.assertEqual(found.expire, ())

    def test_a_recovered_loopers_ask_is_expired(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        found = deathask.plan_pass({}, [looper, helper], [live], NOW)
        self.assertEqual(found.expire, ((9, "Looper", ""),))
        self.assertEqual(found.posts, ())

    def test_the_empty_pool_expires_every_live_ask(self):
        rows = [ask(9, "Looper"), ask(10, "Other")]
        found = deathask.plan_pass({}, [], rows, NOW)
        self.assertEqual(found.expire, ((9, "Looper", ""), (10, "Other", "")))
        self.assertEqual(found.posts, ())

    def test_expired_asks_free_the_guild_open_cap(self):
        looper, helper = looper_and_mate()
        stale = [
            ask(i, name, expires_at=NOW - datetime.timedelta(minutes=1))
            for i, name in enumerate(("Alpha", "Bravo", "Charlie"), start=1)
        ]
        loops = {name: loop_of(name) for name in ("Alpha", "Bravo", "Charlie")}
        loops["Looper"] = loop_of()
        found = deathask.plan_pass(loops, [looper, helper], stale, NOW)
        self.assertEqual(len(found.expire), 3)
        self.assertEqual([p.asker for p in found.posts], ["Looper"])

    def test_the_switch_is_on_now_that_the_answer_side_exists(self):
        self.assertTrue(deathask.enabled({}))
        self.assertTrue(deathask.enabled({"DEATH_ASK": "on"}))
        self.assertFalse(deathask.enabled({"DEATH_ASK": "off"}))

    def test_a_live_ask_with_a_mate_in_reach_gets_one_yes_from_that_mate(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        found = deathask.plan_pass(
            {"Looper": loop_of()}, [looper, helper], [live], NOW, answers=[]
        )
        self.assertEqual(len(found.replies), 1)
        reply = found.replies[0]
        self.assertEqual(reply.ask_id, 9)
        self.assertEqual(reply.member, "Helper")
        self.assertEqual(reply.role, gs.DPS)
        self.assertEqual(reply.stance, gs.HELPS)
        self.assertIn("Hillsbrad", reply.said)

    def test_a_live_ask_with_no_mate_in_reach_gets_no_yes(self):
        looper, _helper = looper_and_mate()
        far = mate("Distant", 28, 2, at=(90000.0, 90000.0), zone_id=HILLSBRAD)
        live = ask(9, "Looper")
        found = deathask.plan_pass(
            {"Looper": loop_of()}, [looper, far], [live], NOW, answers=[]
        )
        self.assertEqual(found.replies, ())

    def test_an_ask_that_already_has_a_yes_gets_no_second_yes(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        yes = gs.answer_from_row(
            {
                "id": 1,
                "ask_id": 9,
                "member": "Helper",
                "role": "dps",
                "stance": "help",
                "said": "",
                "state": "yes",
            }
        )
        found = deathask.plan_pass(
            {"Looper": loop_of()}, [looper, helper], [live], NOW, answers=[yes]
        )
        self.assertEqual(found.replies, ())

    def test_a_held_mate_does_not_answer(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        found = deathask.plan_pass(
            {"Looper": loop_of()},
            [looper, helper],
            [live],
            NOW,
            held={"Helper": "on a guild job"},
            answers=[],
        )
        self.assertEqual(found.replies, ())

    def test_one_mate_answers_only_one_ask_a_pass(self):
        looper, helper = looper_and_mate()
        other = mate("Other", 25, 1, at=NEAR, zone_id=HILLSBRAD)
        asks = [ask(9, "Looper"), ask(10, "Other")]
        loops = {"Looper": loop_of(), "Other": loop_of("Other", 25)}
        found = deathask.plan_pass(
            loops, [looper, other, helper], asks, NOW, answers=[]
        )
        self.assertEqual(len(found.replies), 1)
        self.assertEqual(found.replies[0].member, "Helper")

    def test_an_expiring_ask_gets_no_yes(self):
        looper, helper = looper_and_mate()
        stale = ask(9, "Looper", expires_at=NOW - datetime.timedelta(minutes=1))
        found = deathask.plan_pass(
            {"Looper": loop_of()}, [looper, helper], [stale], NOW, answers=[]
        )
        self.assertEqual(found.expire, ((9, "Looper", ""),))
        self.assertEqual(found.replies, ())

    def test_a_held_looper_is_not_asked_for(self):
        looper, helper = looper_and_mate()
        found = deathask.plan_pass(
            {"Looper": loop_of()},
            [looper, helper],
            [],
            NOW,
            held={"Looper": "on a guild job"},
        )
        self.assertEqual(found.posts, ())


class DeathLoopSpokenNames(unittest.TestCase):
    def test_a_mate_who_spoke_a_yes_this_pass_does_not_answer_a_death_ask(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        found = deathask.plan_pass(
            {"Looper": loop_of()},
            [looper, helper],
            [live],
            NOW,
            answers=[],
            spoken={"Helper"},
        )
        self.assertEqual(found.replies, ())

    def test_the_next_mate_in_reach_answers_when_the_first_already_spoke(self):
        looper, helper = looper_and_mate()
        second = mate("Second", 27, 2, at=NEAR, zone_id=HILLSBRAD)
        live = ask(9, "Looper")
        found = deathask.plan_pass(
            {"Looper": loop_of()},
            [looper, helper, second],
            [live],
            NOW,
            answers=[],
            spoken={"Helper"},
        )
        self.assertEqual([r.member for r in found.replies], ["Second"])

    def test_the_death_reply_cap_is_its_own_constant(self):
        self.assertEqual(deathask.REPLIES_PER_PASS, 4)

    def test_the_bridge_pass_carries_spoken_names_into_the_death_pass(self):
        import os
        import types
        from unittest import mock

        from _stub_modules import PYMYSQL, fresh_import, stub_modules

        stub = types.ModuleType("discord")

        class Client:
            def __init__(self, *args, **kwargs):
                pass

        stub.Client = Client
        with stub_modules(pymysql=PYMYSQL):
            bridge = fresh_import("bridge", discord=stub, pymysql=PYMYSQL)

        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        facts = {
            "death_loops": {"Looper": loop_of()},
            "asks": [live],
            "answers": [],
            "now": NOW,
        }
        with mock.patch.dict(os.environ, {"DEATH_ASK": "on"}):
            found = bridge._death_ask_pass(
                facts, [looper, helper], {}, spoken={"Helper"}
            )
        self.assertEqual(found.replies, ())

    def test_the_social_pass_feeds_its_reply_names_to_the_death_pass(self):
        import types

        import source_utils
        from _stub_modules import PYMYSQL, fresh_import, stub_modules

        stub = types.ModuleType("discord")

        class Client:
            def __init__(self, *args, **kwargs):
                pass

        stub.Client = Client
        with stub_modules(pymysql=PYMYSQL):
            bridge = fresh_import("bridge", discord=stub, pymysql=PYMYSQL)
        body = source_utils.function_source(bridge.Bridge._guild_social_once)
        self.assertIn("spoken={r.member for r in social.replies}", body)
        self.assertLess(
            body.index("social = _with_class_asks(social, quest_pass)"),
            body.index("_death_ask_pass(facts, mates, held,"),
        )


class DeathLoopSeatedNames(unittest.TestCase):
    def test_a_member_seated_in_a_run_formed_this_pass_does_not_answer(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        found = deathask.plan_pass(
            {"Looper": loop_of()},
            [looper, helper],
            [live],
            NOW,
            answers=[],
            seated={"Helper"},
        )
        self.assertEqual(found.replies, ())

    def test_the_next_mate_answers_when_the_first_is_seated_this_pass(self):
        looper, helper = looper_and_mate()
        second = mate("Second", 27, 2, at=NEAR, zone_id=HILLSBRAD)
        live = ask(9, "Looper")
        found = deathask.plan_pass(
            {"Looper": loop_of()},
            [looper, helper, second],
            [live],
            NOW,
            answers=[],
            seated={"Helper"},
        )
        self.assertEqual([r.member for r in found.replies], ["Second"])

    def test_a_seated_member_is_not_named_in_reach_for_a_new_post(self):
        looper, helper = looper_and_mate()
        found = deathask.plan_pass(
            {"Looper": loop_of()}, [looper, helper], [], NOW, seated={"Helper"}
        )
        self.assertEqual(found.posts, ())

    def test_the_bridge_pass_carries_seated_names_into_the_death_pass(self):
        import os
        import types
        from unittest import mock

        from _stub_modules import PYMYSQL, fresh_import, stub_modules

        stub = types.ModuleType("discord")

        class Client:
            def __init__(self, *args, **kwargs):
                pass

        stub.Client = Client
        with stub_modules(pymysql=PYMYSQL):
            bridge = fresh_import("bridge", discord=stub, pymysql=PYMYSQL)

        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        facts = {
            "death_loops": {"Looper": loop_of()},
            "asks": [live],
            "answers": [],
            "now": NOW,
        }
        with mock.patch.dict(os.environ, {"DEATH_ASK": "on"}):
            found = bridge._death_ask_pass(
                facts, [looper, helper], {}, seated={"Helper"}
            )
        self.assertEqual(found.replies, ())

    def test_the_social_pass_feeds_its_party_names_to_the_death_pass(self):
        import types

        import source_utils
        from _stub_modules import PYMYSQL, fresh_import, stub_modules

        stub = types.ModuleType("discord")

        class Client:
            def __init__(self, *args, **kwargs):
                pass

        stub.Client = Client
        with stub_modules(pymysql=PYMYSQL):
            bridge = fresh_import("bridge", discord=stub, pymysql=PYMYSQL)
        body = source_utils.function_source(bridge.Bridge._guild_social_once)
        self.assertIn("seated=seated_names", body)
        self.assertIn(
            "seated_names = {name for run in parties for name in run.names()}", body
        )
        self.assertIn("seated_names |= set(social.form.composition.names)", body)


def yes_for(ask_id, member):
    return gs.answer_from_row(
        {
            "id": 1,
            "ask_id": ask_id,
            "member": member,
            "role": "dps",
            "stance": "help",
            "said": "",
            "state": "yes",
        }
    )


class DeathLoopFilled(unittest.TestCase):
    def test_a_live_ask_holding_a_standing_yes_is_filled(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        found = deathask.plan_pass(
            {"Looper": loop_of()},
            [looper, helper],
            [live],
            NOW,
            answers=[yes_for(9, "Helper")],
        )
        self.assertEqual(found.filled, (9,))
        self.assertEqual(found.replies, ())

    def test_a_yes_drawn_this_pass_fills_the_ask_in_the_same_pass(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        found = deathask.plan_pass(
            {"Looper": loop_of()}, [looper, helper], [live], NOW, answers=[]
        )
        self.assertEqual([r.member for r in found.replies], ["Helper"])
        self.assertEqual(found.filled, (9,))

    def test_a_standing_yes_from_a_held_helper_does_not_fill(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        found = deathask.plan_pass(
            {"Looper": loop_of()},
            [looper, helper],
            [live],
            NOW,
            held={"Helper": "on a guild job"},
            answers=[yes_for(9, "Helper")],
        )
        self.assertEqual(found.filled, ())

    def test_a_standing_yes_for_a_held_asker_does_not_fill(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        found = deathask.plan_pass(
            {"Looper": loop_of()},
            [looper, helper],
            [live],
            NOW,
            held={"Looper": "on a guild job"},
            answers=[yes_for(9, "Helper")],
        )
        self.assertEqual(found.filled, ())

    def test_a_standing_yes_from_a_seated_helper_does_not_fill(self):
        looper, helper = looper_and_mate()
        live = ask(9, "Looper")
        found = deathask.plan_pass(
            {"Looper": loop_of()},
            [looper, helper],
            [live],
            NOW,
            answers=[yes_for(9, "Helper")],
            seated={"Helper"},
        )
        self.assertEqual(found.filled, ())

    def test_the_social_pass_carries_the_death_pass_filled_ids(self):
        import types

        import source_utils
        from _stub_modules import PYMYSQL, fresh_import, stub_modules

        stub = types.ModuleType("discord")

        class Client:
            def __init__(self, *args, **kwargs):
                pass

        stub.Client = Client
        with stub_modules(pymysql=PYMYSQL):
            bridge = fresh_import("bridge", discord=stub, pymysql=PYMYSQL)
        body = source_utils.function_source(bridge.Bridge._guild_social_once)
        self.assertIn("filled=social.filled + death_pass.filled", body)
        self.assertIn("or death_pass.filled", body)


def risk_of(name="Sloper", deaths=3, level=26):
    return deathloop.Risk(
        name=name,
        zone=HILLSBRAD,
        map_id=0,
        deaths=deaths,
        killer="Hillsbrad Farmer",
        level=level,
        first_age=3000,
        last_age=120,
        trigger="died %d times within an hour" % deaths,
    )


def sloper_and_mate():
    return mate("Sloper", 26, 1, at=NEAR, zone_id=HILLSBRAD), mate(
        "Helper", 28, 2, at=NEAR, zone_id=HILLSBRAD
    )


class DeathSlopeAsks(unittest.TestCase):
    """The pre-wedge slope (#2636, first slice): a member at 3+ deaths in
    an hour in one zone, below the loop flag, gets the same help route a
    looper gets, before the loop forms."""

    def test_a_slope_member_with_a_mate_in_reach_gets_one_deathloop_post(self):
        sloper, helper = sloper_and_mate()
        found = deathask.plan_pass(
            {}, [sloper, helper], [], NOW, risks={"Sloper": risk_of()}
        )
        self.assertEqual(len(found.posts), 1)
        post = found.posts[0]
        self.assertEqual(post.asker, "Sloper")
        self.assertEqual(post.kind, "deathloop")
        self.assertEqual(post.target, "deathloop:%d" % HILLSBRAD)
        self.assertTrue(post.said.startswith("I've already died "))

    def test_a_two_death_risk_is_not_asked_for_yet(self):
        sloper, helper = sloper_and_mate()
        found = deathask.plan_pass(
            {}, [sloper, helper], [], NOW, risks={"Sloper": risk_of(deaths=2)}
        )
        self.assertEqual(found.posts, ())

    def test_a_looping_member_on_the_slope_gets_only_the_loop_post(self):
        looper, helper = looper_and_mate()
        found = deathask.plan_pass(
            {"Looper": loop_of()},
            [looper, helper],
            [],
            NOW,
            risks={"Looper": risk_of(name="Looper", deaths=4)},
        )
        self.assertEqual(len(found.posts), 1)
        self.assertEqual(found.posts[0].asker, "Looper")
        self.assertTrue(found.posts[0].said.startswith("Keep dying "))

    def test_a_slope_members_live_ask_is_not_expired_or_reposted(self):
        sloper, helper = sloper_and_mate()
        live = ask(9, "Sloper")
        found = deathask.plan_pass(
            {}, [sloper, helper], [live], NOW, risks={"Sloper": risk_of()}
        )
        self.assertEqual(found.expire, ())
        self.assertEqual(found.posts, ())

    def test_a_slope_members_live_ask_draws_a_yes(self):
        sloper, helper = sloper_and_mate()
        live = ask(9, "Sloper")
        found = deathask.plan_pass(
            {}, [sloper, helper], [live], NOW, risks={"Sloper": risk_of()}
        )
        self.assertEqual(len(found.replies), 1)
        self.assertEqual(found.replies[0].member, "Helper")

    def test_the_bridge_pass_carries_risks_into_the_death_pass(self):
        import os
        import types
        from unittest import mock

        from _stub_modules import PYMYSQL, fresh_import, stub_modules

        stub = types.ModuleType("discord")

        class Client:
            def __init__(self, *args, **kwargs):
                pass

        stub.Client = Client
        with stub_modules(pymysql=PYMYSQL):
            bridge = fresh_import("bridge", discord=stub, pymysql=PYMYSQL)

        sloper, helper = sloper_and_mate()
        facts = {
            "death_loops": {},
            "death_risks": {"Sloper": risk_of()},
            "asks": [],
            "answers": [],
            "now": NOW,
        }
        with mock.patch.dict(os.environ, {"DEATH_ASK": "on"}):
            found = bridge._death_ask_pass(facts, [sloper, helper], {})
        self.assertEqual(len(found.posts), 1)
        self.assertEqual(found.posts[0].asker, "Sloper")


def yes(id_, ask_id, member):
    return gs.answer_from_row(
        {
            "id": id_,
            "ask_id": ask_id,
            "member": member,
            "role": "dps",
            "stance": "help",
            "said": "",
            "state": "yes",
            "created_at": NOW - datetime.timedelta(minutes=30),
        }
    )


class AYesOnAClosedAskHoldsNobody(unittest.TestCase):
    """Live ask 65039 (#3548): the reason named a mate in reach and the ask
    expired with no answer. Expiry closes the ask row and leaves its yes
    standing, so the mate who helped once was read as busy for as long as the
    pass read that old ask."""

    def old_ask(self):
        return ask(
            6,
            "Earlier",
            state="expired",
            created_at=NOW - datetime.timedelta(minutes=40),
            expires_at=NOW - datetime.timedelta(minutes=30),
        )

    def test_the_named_helper_still_answers_after_an_old_yes(self):
        looper, helper = looper_and_mate()
        found = deathask.plan_pass(
            {"Looper": loop_of()},
            [looper, helper],
            [self.old_ask(), ask(7, "Looper", reason="Helper is in reach")],
            NOW,
            answers=[yes(1, 6, "Helper")],
        )
        self.assertEqual([(r.ask_id, r.member) for r in found.replies], [(7, "Helper")])
        self.assertEqual(found.filled, (7,))
        cur, conn = mock.MagicMock(), mock.MagicMock()
        conn.__enter__.return_value = conn
        conn.cursor.return_value.__enter__.return_value = cur
        with (
            mock.patch.object(bridge, "_connect", return_value=conn),
            mock.patch.object(bridge, "_insert_speak"),
        ):
            bridge._write_guild_social(found)
        written = [c.args for c in cur.execute.call_args_list]
        saved = [args for sql, args in written if sql == gs.INSERT_ANSWER_SQL]
        self.assertEqual([row[:2] for row in saved], [(7, "Helper")])

    def test_a_yes_on_a_live_ask_is_not_named_in_a_new_post(self):
        looper, helper = looper_and_mate()
        live = ask(6, "Earlier", state="filled")
        found = deathask.plan_pass(
            {"Looper": loop_of(), "Earlier": loop_of("Earlier")},
            [looper, helper],
            [live],
            NOW,
            answers=[yes(1, 6, "Helper")],
        )
        self.assertEqual(found.posts, ())

    def test_a_mate_who_spoke_this_pass_is_not_named_in_a_new_post(self):
        looper, helper = looper_and_mate()
        found = deathask.plan_pass(
            {"Looper": loop_of()}, [looper, helper], [], NOW, spoken={"Helper"}
        )
        self.assertEqual(found.posts, ())

    def test_one_mate_is_promised_to_one_new_ask_only(self):
        looper, helper = looper_and_mate()
        other = mate("Other", 26, 3, at=NEAR, zone_id=HILLSBRAD)
        found = deathask.plan_pass(
            {"Looper": loop_of(), "Other": loop_of("Other")},
            [looper, other, helper],
            [],
            NOW,
        )
        self.assertEqual([p.asker for p in found.posts], ["Looper"])

    def test_a_mate_about_to_answer_an_open_ask_is_not_promised_again(self):
        looper, helper = looper_and_mate()
        waiting = mate("Waiting", 26, 3, at=NEAR, zone_id=HILLSBRAD)
        found = deathask.plan_pass(
            {"Looper": loop_of(), "Waiting": loop_of("Waiting")},
            [looper, waiting, helper],
            [ask(6, "Waiting")],
            NOW,
        )
        self.assertEqual([(r.ask_id, r.member) for r in found.replies], [(6, "Helper")])
        self.assertEqual(found.posts, ())


def promised(id_, asker, helper, **kw):
    reason = "%s is in reach to group up for the way out" % helper
    return ask(id_, asker, reason=reason, **kw)


def closing(id_, asker, helper):
    return promised(id_, asker, helper, expires_at=NOW - datetime.timedelta(seconds=1))


class TheNamedHelperAnswersItsOwnAsk(unittest.TestCase):
    """#3548: asks closed with a mate named in reach and no yes. An older ask
    took the nearest mate first, even the one a newer ask had named."""

    def test_an_older_ask_does_not_take_a_newer_asks_named_helper(self):
        mates = [
            mate("Early", 26, 1, at=NEAR, zone_id=HILLSBRAD),
            mate("Looper", 26, 3, at=NEAR, zone_id=HILLSBRAD),
            mate("Aaa", 26, 2, at=NEAR, zone_id=HILLSBRAD),
            mate("Zzz", 28, 4, at=NEAR, zone_id=HILLSBRAD),
        ]
        loops = {"Early": loop_of("Early"), "Looper": loop_of()}
        asks = [promised(6, "Early", "Gone"), promised(7, "Looper", "Aaa")]
        found = deathask.plan_pass(loops, mates, asks, NOW)
        self.assertEqual(
            [(r.ask_id, r.member) for r in found.replies], [(6, "Zzz"), (7, "Aaa")]
        )

    def test_a_post_does_not_name_a_mate_an_open_ask_still_waits_on(self):
        looper, helper = looper_and_mate()
        other = mate("Other", 26, 3, at=NEAR, zone_id=HILLSBRAD)
        loops = {"Looper": loop_of(), "Other": loop_of("Other")}
        with mock.patch.object(deathask, "REPLIES_PER_PASS", 0):
            found = deathask.plan_pass(
                loops, [looper, other, helper], [promised(7, "Looper", "Helper")], NOW
            )
        self.assertEqual(found.posts, ())


class AnAskClosingWithNoYesSaysWhy(unittest.TestCase):
    def reasons(self, asks, **kw):
        looper, helper = looper_and_mate()
        loops = kw.pop("loops", {"Looper": loop_of()})
        mates = kw.pop("mates", [looper, helper])
        return deathask.plan_pass(loops, mates, asks, NOW, **kw).reasons

    def test_a_held_helper_is_named_with_why_it_was_held(self):
        found = self.reasons(
            [closing(7, "Looper", "Helper")], held={"Helper": "mid job"}
        )
        self.assertEqual(
            found, ((7, "closed with no yes: Helper was not free: mid job"),)
        )

    def test_a_recovered_asker_is_named(self):
        found = self.reasons([promised(7, "Looper", "Helper")], loops={})
        self.assertEqual(
            found, ((7, "closed with no yes: Looper left the death loop"),)
        )

    def test_a_helper_that_walked_off_is_named(self):
        looper, _helper = looper_and_mate()
        far = mate("Helper", 28, 2, at=(90000.0, 90000.0), zone_id=HILLSBRAD)
        found = self.reasons([closing(7, "Looper", "Helper")], mates=[looper, far])
        self.assertEqual(
            found, ((7, "closed with no yes: Helper was no longer in reach"),)
        )

    def test_an_ask_that_drew_a_yes_keeps_its_reason(self):
        found = self.reasons(
            [closing(7, "Looper", "Helper")], answers=[yes(1, 7, "Helper")]
        )
        self.assertEqual(found, ())

    def test_a_live_ask_keeps_its_promise(self):
        found = self.reasons(
            [promised(7, "Looper", "Helper")], held={"Helper": "mid job"}
        )
        self.assertEqual(found, ())

    def test_the_social_pass_writes_the_death_pass_reasons(self):
        bridge_source = (
            pathlib.Path(deathask.__file__).parent / "bridge.py"
        ).read_text(encoding="utf-8")
        self.assertIn("reasons=social.reasons + death_pass.reasons", bridge_source)


if __name__ == "__main__":
    unittest.main()
