"""Tests for natural-language run orders (quadseven/wow-overseer#4623).

Covers the public seams:
- Parser seam: talkorder.parse()
- Pre-flight seam: talkorder.preflight()
- Order-write seam: decree.plan_order(section="talk") and map_server._apply_order()
- Named extra raid seats seam: spirerun.lineup(..., extras=...)
- The operator page's form and the order states under it
- Live state & run-record evidence seam: talkorder.derive_state() and apiv2/evidence
"""

import contextlib
import io
import json
import os
import pathlib
import shutil
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from _stub_modules import PYMYSQL, stub_modules
from test_guildsocial_bridge import bridge

HERE = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

with stub_modules(pymysql=PYMYSQL):
    import apiv2
    import campaignqueue
    import decree
    import map_server
    import raidroles
    import raidrun
    import spirerun
    import talkorder
    from apiv2 import evidence, run_orders

FAMILIES = {
    "Grug": ("Grug", "Bork", "Grog", "Og", "Ugga"),
    "Zug": ("Zug", "Oz", "Uzza", "Zork", "Zrog"),
    "Tug": ("Tug", "Ot", "Tork", "Trog", "Utta"),
    "Jug": ("Jug", "Jork", "Jrog", "Oj", "Ujja"),
}

EXTRAS_FIVE = ("Krag", "Morn", "Tusk", "Vex", "Zul")


def _roster_rows():
    rows = []
    for fam, names in FAMILIES.items():
        for idx, name in enumerate(names):
            rows.append(
                {
                    "name": name,
                    "family": fam,
                    "lead": 1 if idx == 0 else 0,
                    "enabled": 1,
                    "job": "quest",
                    "dungeon_runs_wanted": 0,
                    "dungeon_runs_done": 0,
                    "travel_npc": "",
                }
            )
    return rows


def _healthy_world(extra_names=EXTRAS_FIVE):
    all_names = [n for names in FAMILIES.values() for n in names] + list(extra_names)
    characters = {
        n: {"name": n, "level": 60, "class_id": 1, "race": 2, "map_id": 0}
        for n in all_names
    }
    presence = {
        n: {"online": True, "life": "alive", "fresh_at": 1700000000} for n in all_names
    }
    return characters, presence, {}


class ParserSeamTests(unittest.TestCase):
    def test_parses_family_only_ubrs_order(self):
        got = talkorder.parse("run UBRS with Grug's family", FAMILIES)
        self.assertTrue(got.ok, got.refusal)
        self.assertEqual(got.keyword, "ubrs")
        self.assertEqual(got.family, "Grug")
        self.assertEqual(got.family_members, FAMILIES["Grug"])
        self.assertEqual(got.extra_members, ())
        self.assertEqual(got.party, FAMILIES["Grug"])
        self.assertEqual(got.seat_cap, 10)

    def test_parses_ubrs_order_with_five_named_extras_and_now(self):
        text = "run UBRS with Grug's family and Krag, Morn, Tusk, Vex, Zul now"
        got = talkorder.parse(text, FAMILIES)
        self.assertTrue(got.ok, got.refusal)
        self.assertEqual(got.keyword, "ubrs")
        self.assertEqual(got.family, "Grug")
        self.assertEqual(got.extra_members, EXTRAS_FIVE)
        self.assertEqual(len(got.party), 10)

    def test_parses_these_n_others_colon_phrasing(self):
        text = (
            "run Upper Blackrock Spire with Grug's family "
            "and these 5 others: Krag, Morn, Tusk, Vex, and Zul now"
        )
        got = talkorder.parse(text, FAMILIES)
        self.assertTrue(got.ok, got.refusal)
        self.assertEqual(got.keyword, "ubrs")
        self.assertEqual(got.family, "Grug")
        self.assertEqual(got.extra_members, EXTRAS_FIVE)

    def test_parses_five_man_dungeon_without_extras(self):
        got = talkorder.parse("run Deadmines with Zug's family now", FAMILIES)
        self.assertTrue(got.ok, got.refusal)
        self.assertEqual(got.keyword, "deadmines")
        self.assertEqual(got.family, "Zug")
        self.assertEqual(got.seat_cap, 5)
        self.assertEqual(got.extra_members, ())

    def test_refuses_unknown_dungeon_with_specific_reason(self):
        got = talkorder.parse("run Sunwell Plateau with Grug's family", FAMILIES)
        self.assertFalse(got.ok)
        self.assertIn("sunwell", got.refusal.lower())

    def test_refuses_unknown_family_with_specific_reason(self):
        got = talkorder.parse("run UBRS with Thrall's family", FAMILIES)
        self.assertFalse(got.ok)
        self.assertIn("thrall", got.refusal.lower())

    def test_refuses_unnamed_others_placeholder_instead_of_silent_noop(self):
        got = talkorder.parse(
            "run UBRS with Grug's family and these 5 others now", FAMILIES
        )
        self.assertFalse(got.ok)
        self.assertTrue(got.refusal)
        self.assertIn("name", got.refusal.lower())

    def test_refuses_more_than_five_extras_for_ubrs(self):
        text = "run UBRS with Grug's family and Krag, Morn, Tusk, Vex, Zul, Extra6 now"
        got = talkorder.parse(text, FAMILIES)
        self.assertFalse(got.ok)
        self.assertIn("10", got.refusal)

    def test_refuses_extras_exceeding_five_man_dungeon_capacity(self):
        got = talkorder.parse("run Deadmines with Grug's family and Krag", FAMILIES)
        self.assertFalse(got.ok)
        self.assertIn("5", got.refusal)

    def test_an_ordinary_sentence_is_kept_word_for_word(self):
        said = "run UBRS with Grug's family and Krag, Morn now"
        self.assertEqual(said, talkorder.parse(said, FAMILIES).text)
        self.assertEqual(talkorder._clean_sentence("run UBRS"), "run UBRS")

    def test_refuses_empty_order(self):
        got = talkorder.parse("   ", FAMILIES)
        self.assertFalse(got.ok)
        self.assertTrue(got.refusal)


class PreflightSeamTests(unittest.TestCase):
    def test_passes_when_all_named_members_exist_online_alive_and_family_free(self):
        parsed = talkorder.parse(
            "run UBRS with Grug's family and Krag, Morn, Tusk, Vex, Zul now", FAMILIES
        )
        characters, presence, active = _healthy_world()
        res = talkorder.preflight(
            parsed, characters=characters, presence=presence, active_runs=active
        )
        self.assertTrue(res.ok, res.refusal)
        self.assertEqual(res.party, FAMILIES["Grug"] + EXTRAS_FIVE)
        self.assertEqual(res.extra_members, EXTRAS_FIVE)

    def test_refuses_unknown_member(self):
        parsed = talkorder.parse("run UBRS with Grug's family and Ghostbot", FAMILIES)
        characters, presence, active = _healthy_world()
        res = talkorder.preflight(
            parsed, characters=characters, presence=presence, active_runs=active
        )
        self.assertFalse(res.ok)
        self.assertIn("Ghostbot", res.refusal)

    def test_refuses_offline_member(self):
        parsed = talkorder.parse("run UBRS with Grug's family and Krag", FAMILIES)
        characters, presence, active = _healthy_world()
        presence["Krag"] = {"online": False, "life": None, "fresh_at": None}
        res = talkorder.preflight(
            parsed, characters=characters, presence=presence, active_runs=active
        )
        self.assertFalse(res.ok)
        self.assertIn("Krag", res.refusal)
        self.assertIn("offline", res.refusal.lower())

    def test_refuses_dead_or_ghost_member(self):
        for life in ("dead", "ghost"):
            with self.subTest(life=life):
                parsed = talkorder.parse("run UBRS with Grug's family", FAMILIES)
                characters, presence, active = _healthy_world()
                presence["Bork"] = {
                    "online": True,
                    "life": life,
                    "fresh_at": 1700000000,
                }
                res = talkorder.preflight(
                    parsed, characters=characters, presence=presence, active_runs=active
                )
                self.assertFalse(res.ok)
                self.assertIn("Bork", res.refusal)

    def test_refuses_a_member_the_raid_would_leave_out(self):
        # 6 is the Death Knight in the game's ChrClasses.dbc.
        parsed = talkorder.parse("run UBRS with Grug's family and Krag", FAMILIES)
        for change, reason in (
            ({"class_id": 6}, "Death Knight never sits in this raid: Krag"),
            ({"level": spirerun.FLOOR - 1}, "Below level %d: Krag" % spirerun.FLOOR),
        ):
            with self.subTest(reason=reason):
                characters, presence, active = _healthy_world()
                characters["Krag"] = dict(characters["Krag"], **change)
                got = talkorder.preflight(
                    parsed,
                    characters=characters,
                    presence=presence,
                    active_runs=active,
                )
                self.assertFalse(got.ok)
                self.assertIn(reason, got.refusal)

    def test_refuses_when_family_already_inside_another_run(self):
        parsed = talkorder.parse("run UBRS with Grug's family", FAMILIES)
        characters, presence, _ = _healthy_world()
        active = {"Grug": {"id": 42, "dungeon": "Blackrock Depths", "state": "inside"}}
        res = talkorder.preflight(
            parsed, characters=characters, presence=presence, active_runs=active
        )
        self.assertFalse(res.ok)
        self.assertIn("Grug", res.refusal)
        self.assertIn("Blackrock Depths", res.refusal)


class OrderWriteSeamTests(unittest.TestCase):
    def test_accepted_talk_order_plans_exactly_one_queue_order(self):
        characters, presence, active = _healthy_world()
        facts = {
            "characters": characters,
            "presence": presence,
            "active_runs": active,
        }
        order = decree.plan_order(
            {
                "section": decree.TALK,
                "text": "run UBRS with Grug's family and Krag, Morn, Tusk, Vex, Zul now",
            },
            _roster_rows(),
            talk_facts=facts,
        )
        self.assertEqual(order.refusal, "")
        self.assertIsNotNone(order.queue)
        self.assertEqual(order.queue.family, "Grug")
        self.assertEqual(len(order.queue.entries), 1)
        self.assertEqual(order.queue.entries[0].keyword, "ubrs")
        self.assertEqual(order.queue.entries[0].runs, 1)
        self.assertIsNotNone(order.talk)
        self.assertEqual(order.talk.extra_members, EXTRAS_FIVE)
        self.assertEqual(order.talk.party, FAMILIES["Grug"] + EXTRAS_FIVE)

    def test_a_molten_core_sentence_is_a_first_kill_and_the_page_says_so(self):
        characters, presence, active = _healthy_world()
        facts = dict(characters=characters, presence=presence, active_runs=active)
        for words, first in (
            ("Molten Core", True),
            ("Molten Core First Kill", True),
            ("UBRS", False),
        ):
            with self.subTest(words=words):
                order = decree.plan_order(
                    {
                        "section": decree.TALK,
                        "text": "run %s with Grug's family" % words,
                    },
                    _roster_rows(),
                    talk_facts=facts,
                )
                self.assertEqual(order.refusal, "")
                self.assertEqual(order.queue.entries[0].first_kill, first)
                self.assertEqual("as a first kill" in order.says, first)
        said = talkorder.parse("run UBRS first kill with Grug's family", FAMILIES)
        self.assertIn("Molten Core only", said.refusal)

    def test_the_page_writes_the_statement_the_entry_asks_for(self):
        """The plain statement lost the first kill and the item without a word."""
        entry = campaignqueue.Entry
        for asked, statement, last in (
            (entry("mc", 1, first_kill=True), campaignqueue.FIRST_KILL_INSERT_SQL, "w"),
            (entry("deadmines", 5, goal_item=123), campaignqueue.ITEM_INSERT_SQL, 123),
            (entry("ubrs", 1), campaignqueue.INSERT_SQL, "w"),
        ):
            with self.subTest(keyword=asked.keyword):
                cur = mock.Mock(rowcount=0)
                plan = campaignqueue.Plan("Grug", "", (asked,), False, "", source="w")
                self.assertEqual(map_server._apply_queue(cur, plan), 1)
                sent = [c.args for c in cur.execute.call_args_list]
                written = [a for a in sent if a[0] == statement]
                self.assertEqual(len(written), 1)
                self.assertEqual(written[0][1][-1], last)
                self.assertEqual(statement.count("%s"), len(written[0][1]))

    def test_refused_talk_order_writes_nothing(self):
        characters, presence, active = _healthy_world()
        presence["Ugga"] = {"online": False, "life": None, "fresh_at": None}
        order = decree.plan_order(
            {"section": decree.TALK, "text": "run UBRS with Grug's family"},
            _roster_rows(),
            talk_facts={
                "characters": characters,
                "presence": presence,
                "active_runs": active,
            },
        )
        self.assertTrue(order.refusal)
        self.assertIn("Ugga", order.refusal)
        self.assertIsNone(order.queue)
        self.assertIsNone(order.talk)
        self.assertEqual(order.rows, ())
        self.assertEqual(order.updates, ())

    def test_apply_order_writes_one_queue_entry_and_one_run_record(self):
        characters, presence, active = _healthy_world()
        order = decree.plan_order(
            {"section": decree.TALK, "text": "run UBRS with Grug's family"},
            _roster_rows(),
            talk_facts={
                "characters": characters,
                "presence": presence,
                "active_runs": active,
            },
        )
        executed = []

        class FakeCursor:
            rowcount = 1
            lastrowid = 99

            def execute(self, sql, params=()):
                executed.append((sql, params))

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        class FakeConn:
            closed = False

            def cursor(self):
                return FakeCursor()

            def close(self):
                self.closed = True

        conn = FakeConn()
        with mock.patch.object(map_server, "_connect", return_value=conn):
            changed = map_server._apply_order(order)

        self.assertGreaterEqual(changed, 1)
        self.assertTrue(conn.closed)
        queue_inserts = [p for sql, p in executed if sql == campaignqueue.INSERT_SQL]
        self.assertEqual(len(queue_inserts), 1)
        self.assertEqual(queue_inserts[0][0], "Grug")
        self.assertEqual(queue_inserts[0][2], "ubrs")
        self.assertEqual(queue_inserts[0][3], 1)
        order_inserts = [p for sql, p in executed if sql == talkorder.INSERT_SQL]
        self.assertEqual(len(order_inserts), 1)
        self.assertEqual(order_inserts[0][0], "Grug")
        self.assertEqual(order_inserts[0][1], "ubrs")
        self.assertEqual(json.loads(order_inserts[0][3]), list(FAMILIES["Grug"]))


class NamedRaidSeatsSeamTests(unittest.TestCase):
    def test_spirerun_lineup_honors_named_extras(self):
        members = [
            {"name": n, "level": 60, "class_id": 1, "race": 2}
            for n in list(FAMILIES["Grug"]) + list(EXTRAS_FIVE) + ["Other1", "Other2"]
        ]
        ten = spirerun.lineup(members, list(FAMILIES["Grug"]), extras=list(EXTRAS_FIVE))
        seated = {m["name"] for g in ten.as_dict()["groups"] for m in g["members"]}
        self.assertEqual(seated, set(FAMILIES["Grug"]) | set(EXTRAS_FIVE))


class LiveStateAndEvidenceSeamTests(unittest.TestCase):
    def _base_order(self):
        return {
            "id": 7,
            "family": "Grug",
            "keyword": "ubrs",
            "dungeon": "Upper Blackrock Spire",
            "party_json": json.dumps(list(FAMILIES["Grug"] + EXTRAS_FIVE)),
            "extra_json": json.dumps(list(EXTRAS_FIVE)),
            "order_text": "run UBRS with Grug's family and Krag, Morn, Tusk, Vex, Zul now",
            "state": "accepted",
            "outcome": "",
            "failure_point": "",
            "run_id": None,
            "created_at": "2026-12-25 10:00:00",
            "updated_at": "2026-12-25 10:00:00",
        }

    def test_derives_all_six_live_states(self):
        base = self._base_order()

        accepted = talkorder.derive_state(
            base, queue_row={"status": "pending"}, run_row=None, events=[]
        )
        self.assertEqual(accepted["state"], "accepted")

        grouping = talkorder.derive_state(
            base, queue_row={"status": "active"}, run_row=None, events=[]
        )
        self.assertEqual(grouping["state"], "grouping")

        traveling = talkorder.derive_state(
            base,
            queue_row={"status": "active"},
            run_row=None,
            events=[{"kind": "phase", "detail": "IDLE -> GATHERING (ubrs)"}],
        )
        self.assertEqual(traveling["state"], "traveling")

        inside = talkorder.derive_state(
            base,
            queue_row={"status": "active"},
            run_row={
                "id": 55,
                "state": "active",
                "outcome": "",
                "ended_reason": "",
                "ended_at": None,
            },
            events=[{"kind": "phase", "detail": "ENTER -> CLEARING (ubrs)"}],
        )
        self.assertEqual(inside["state"], "inside")
        self.assertEqual(inside["run_id"], 55)

        finished = talkorder.derive_state(
            base,
            queue_row={"status": "done"},
            run_row={
                "id": 55,
                "state": "ended",
                "outcome": "complete",
                "ended_reason": "General Drakkisath defeated",
                "ended_at": "2026-12-25 10:42:00",
            },
            events=[],
        )
        self.assertEqual(finished["state"], "finished")
        self.assertEqual(finished["outcome"], "complete")

        failed = talkorder.derive_state(
            base,
            queue_row={"status": "done"},
            run_row={
                "id": 55,
                "state": "ended",
                "outcome": "wipe",
                "ended_reason": "wiped at Pyroguard Emberseer",
                "ended_at": "2026-12-25 10:25:00",
            },
            events=[],
        )
        self.assertEqual(failed["state"], "failed")
        self.assertEqual(failed["outcome"], "wipe")
        self.assertIn("Pyroguard Emberseer", failed["failure_point"])

    def test_evidence_endpoint_registers_ordered_runs_query(self):
        self.assertIn("ordered_runs", evidence.QUERIES)

    def test_run_orders_v2_route_is_registered_and_derives_live_state(self):
        self.assertIn("/api/v2/run-orders", apiv2.ROUTES)
        order_row = self._base_order()
        queue_row = {"id": 11, "family": "Grug", "keyword": "ubrs", "status": "active"}
        run_row = {
            "id": 55,
            "leader_name": "Grug",
            "map_id": 229,
            "state": "active",
            "outcome": "",
            "ended_reason": "",
            "ended_at": None,
        }
        events = [{"kind": "phase", "detail": "ENTER -> CLEARING (ubrs)"}]

        class FakeRd:
            def rows(self, sql, params=(), *, what=""):
                if what == talkorder.TABLE:
                    return [order_row]
                if what == "overseer_dungeon_queue":
                    return [queue_row]
                if what == "overseer_dungeon_run":
                    return [run_row]
                if what == "overseer_dungeon_run_event":
                    return events
                return []

        ctx = SimpleNamespace(read=FakeRd())
        code, payload = run_orders.run_orders({}, ctx)
        self.assertEqual(code, 200)
        self.assertEqual(len(payload["orders"]), 1)
        self.assertEqual(payload["orders"][0]["state"], "inside")
        self.assertEqual(payload["orders"][0]["run_id"], 55)

    def test_run_orders_scopes_sequential_and_concurrent_runs_distinctly(self):
        first_order = dict(
            self._base_order(),
            id=1,
            created_at="2026-12-25 10:00:00",
        )
        second_order = dict(
            self._base_order(),
            id=2,
            party_json=json.dumps(list(FAMILIES["Grug"]) + list(EXTRAS_FIVE)),
            extra_json=json.dumps(list(EXTRAS_FIVE)),
            created_at="2026-12-25 10:30:00",
        )
        zug_order = dict(
            self._base_order(),
            id=3,
            family="Zug",
            party_json=json.dumps(list(FAMILIES["Zug"])),
            extra_json="[]",
            created_at="2026-12-25 10:31:00",
        )
        runs = [
            {
                "id": 101,
                "leader_name": "Grug",
                "map_id": 229,
                "state": "ended",
                "outcome": "complete",
                "ended_reason": "Defeated General Drakkisath",
                "started_at": "2026-12-25 10:01:00",
                "ended_at": "2026-12-25 10:20:00",
            },
            {
                "id": 102,
                "leader_name": "Grug",
                "map_id": 229,
                "state": "ended",
                "outcome": "wipe",
                "ended_reason": "Wiped at Rend Blackhand",
                "started_at": "2026-12-25 10:31:00",
                "ended_at": "2026-12-25 10:40:00",
            },
            {
                "id": 103,
                "leader_name": "Zug",
                "map_id": 229,
                "state": "active",
                "outcome": "",
                "ended_reason": "",
                "started_at": "2026-12-25 10:32:00",
                "ended_at": None,
            },
        ]

        class FakeRd:
            def rows(self, sql, params=(), *, what=""):
                if what == talkorder.TABLE:
                    return [zug_order, second_order, first_order]
                if what == "overseer_dungeon_queue":
                    return [{"id": 1, "status": "done"}]
                if what == "overseer_dungeon_run":
                    leader, map_id, lo = params[0], params[1], params[2]
                    hi = params[3] if len(params) > 3 else None
                    matched = [
                        r
                        for r in runs
                        if r["leader_name"] == leader
                        and r["map_id"] == map_id
                        and r["started_at"] >= lo
                        and (hi is None or r["started_at"] < hi)
                    ]
                    return matched[:1]
                return []

        code, payload = run_orders.run_orders({}, SimpleNamespace(read=FakeRd()))
        self.assertEqual(code, 200)
        by_id = {o["id"]: o for o in payload["orders"]}
        self.assertEqual(by_id[1]["state"], "finished")
        self.assertEqual(by_id[1]["run_id"], 101)
        self.assertEqual(by_id[2]["state"], "failed")
        self.assertEqual(by_id[2]["run_id"], 102)
        self.assertIn("Rend Blackhand", by_id[2]["failure_point"])
        self.assertEqual(by_id[3]["state"], "inside")
        self.assertEqual(by_id[3]["run_id"], 103)


class DecreeHttpTalkSeamTests(unittest.TestCase):
    def _post(self, body: dict, *, operator_on: bool = True):
        raw = json.dumps(body).encode()

        class FakeHandler(map_server.Handler):
            def __init__(self):
                self.path = "/api/decree"
                self.rfile = io.BytesIO(raw)
                self.headers = {
                    "Content-Length": str(len(raw)),
                    "Content-Type": "application/json",
                }
                self.sent = []

            def _send(self, code, ctype, data):
                self.sent.append((code, ctype, data))

        h = FakeHandler()
        env = {"OVERSEER_OPERATOR_ACTIONS": "1" if operator_on else "0"}
        with mock.patch.dict(os.environ, env):
            h.do_POST()
        code, _ctype, data = h.sent[-1]
        return code, json.loads(data.decode())

    def test_post_decree_talk_accepts_and_returns_accepted_order(self):
        characters, presence, active = _healthy_world()
        facts = {"characters": characters, "presence": presence, "active_runs": active}
        with (
            mock.patch.object(map_server, "_note_module_crossing"),
            mock.patch.object(
                map_server, "_mysql_lock", lambda *_a, **_k: contextlib.nullcontext()
            ),
            mock.patch.object(
                map_server, "_fetch_roster_rows", return_value=_roster_rows()
            ),
            mock.patch.object(map_server, "_fetch_talk_facts", return_value=facts),
            mock.patch.object(map_server, "_apply_order", return_value=2) as apply_mock,
        ):
            code, body = self._post(
                {"section": "talk", "text": "run UBRS with Grug's family"}
            )
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(body["order"]["state"], "accepted")
        self.assertEqual(body["order"]["keyword"], "ubrs")
        apply_mock.assert_called_once()

    def post_with_record_table(self, present):
        """The answer to one order, on a realm with or without the table."""
        characters, presence, active = _healthy_world()
        facts = {"characters": characters, "presence": presence, "active_runs": active}

        class Cursor:
            rowcount = 1
            lastrowid = 99

            def execute(self, sql, params=()):
                if not present and sql in (talkorder.CREATE_SQL, talkorder.INSERT_SQL):
                    raise map_server.pymysql.err.ProgrammingError(1146, "no table")

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        conn = mock.Mock(cursor=Cursor)
        with (
            mock.patch.object(map_server, "_note_module_crossing"),
            mock.patch.object(
                map_server, "_mysql_lock", lambda *_a, **_k: contextlib.nullcontext()
            ),
            mock.patch.object(
                map_server, "_fetch_roster_rows", return_value=_roster_rows()
            ),
            mock.patch.object(map_server, "_fetch_talk_facts", return_value=facts),
            mock.patch.object(map_server, "_connect", return_value=conn),
        ):
            return self._post(
                {"section": "talk", "text": "run UBRS with Grug's family"}
            )

    def test_an_order_whose_record_was_not_written_is_not_called_accepted(self):
        code, body = self.post_with_record_table(present=False)
        self.assertEqual(200, code)
        self.assertEqual("unrecorded", body["order"]["state"])
        self.assertIn("This run is not recorded", body["note"])

    def test_an_order_whose_record_was_written_is_accepted(self):
        _code, body = self.post_with_record_table(present=True)
        self.assertEqual("accepted", body["order"]["state"])
        self.assertNotIn("not recorded", body["note"])

    def test_post_decree_talk_refusal_returns_400_and_writes_nothing(self):
        characters, presence, active = _healthy_world()
        presence["Bork"] = {"online": False, "life": None, "fresh_at": None}
        facts = {"characters": characters, "presence": presence, "active_runs": active}
        with (
            mock.patch.object(map_server, "_note_module_crossing"),
            mock.patch.object(
                map_server, "_mysql_lock", lambda *_a, **_k: contextlib.nullcontext()
            ),
            mock.patch.object(
                map_server, "_fetch_roster_rows", return_value=_roster_rows()
            ),
            mock.patch.object(map_server, "_fetch_talk_facts", return_value=facts),
            mock.patch.object(map_server, "_apply_order") as apply_mock,
        ):
            code, body = self._post(
                {"section": "talk", "text": "run UBRS with Grug's family"}
            )
        self.assertEqual(code, 400)
        self.assertIn("Bork", body["error"])
        apply_mock.assert_not_called()

    def test_post_decree_talk_respects_operator_gate(self):
        code, body = self._post(
            {"section": "talk", "text": "run UBRS with Grug's family"},
            operator_on=False,
        )
        self.assertEqual(code, 403)
        self.assertIn("operator", body["error"].lower())


@unittest.skipUnless(shutil.which("node"), "node is needed to run the app's modules")
class OperatorPageTests(unittest.TestCase):
    """The order's state is drawn on the operator page, only where orders are on."""

    RUNS = "/api/v2/run-orders"

    def page(self, on, orders):
        import test_operator_view as view

        reads = view.on_reads()
        reads["/api/v2/operator"]["data"]["enabled"] = on
        reads[self.RUNS] = {"data": {"orders": orders}, "at": 1, "error": None}
        return view.render_with(reads)

    def order(self, state, **over):
        return dict(
            {
                "family": "Grug",
                "dungeon": "Upper Blackrock Spire",
                "state": state,
                "detail": "Detail of " + state,
            },
            **over,
        )

    def test_every_state_is_drawn_with_the_servers_words(self):
        for state in talkorder.STATES:
            got = self.page(True, [self.order(state)])
            self.assertIn(self.RUNS, got["reads"])
            self.assertIn('data-run-state="%s"' % state, got["html"])
            self.assertIn("Detail of " + state, got["html"])

    def test_a_reason_with_markup_in_it_is_shown_as_text(self):
        html = self.page(True, [self.order("failed", detail="<b>wipe</b>")])["html"]
        self.assertIn("&lt;b&gt;wipe", html)
        self.assertNotIn("<b>wipe", html)

    def test_nothing_is_drawn_or_read_while_orders_are_off(self):
        got = self.page(False, [self.order("inside")])
        self.assertNotIn(self.RUNS, got["reads"])
        self.assertNotIn("data-run-state", got["html"])


class ExtrasOfAnOrderTests(unittest.TestCase):
    """bridge._with_ordered_extras: who the raid's seats must hold."""

    class Cursor:
        def __init__(self, extra_json):
            self.extra_json, self.asked = extra_json, []

        def execute(self, sql, params=()):
            self.asked.append((sql, tuple(params)))

        def fetchone(self):
            return {"extra_json": self.extra_json}

        def fetchall(self):
            return [{"name": n, "level": 60} for n in self.asked[-1][1]]

    def extras(self, extra_json, keyword=raidrun.UPPER_SPIRE):
        cur = self.Cursor(extra_json)
        with mock.patch.object(bridge, "_with_readiness", lambda _cur, rows: rows):
            found = bridge._with_ordered_extras(
                cur, keyword, "Grug", [{"name": "Grug"}, {"name": "Krag"}]
            )
        return found, cur

    def test_a_named_member_of_another_guild_is_read_with_its_talents(self):
        (members, extras), cur = self.extras('["krag", "Morn"]')
        self.assertEqual(["krag", "Morn"], extras)
        self.assertEqual(["Grug", "Krag", "Morn"], [m["name"] for m in members])
        self.assertEqual(("Morn",), cur.asked[-1][1])
        self.assertIn(raidroles.TALENTS_COLUMN, cur.asked[-1][0])

    def test_a_record_that_cannot_be_read_is_said_and_adds_nobody(self):
        with self.assertLogs(bridge.log, "WARNING") as said:
            (members, extras), _ = self.extras("{not json")
        self.assertEqual([], extras)
        self.assertEqual(2, len(members))
        self.assertIn("could not be read", said.output[0])

    def test_another_raid_reads_no_order(self):
        (_, extras), cur = self.extras('["Morn"]', raidrun.MOLTEN_CORE)
        self.assertEqual(([], []), (extras, cur.asked))


if __name__ == "__main__":
    unittest.main()
