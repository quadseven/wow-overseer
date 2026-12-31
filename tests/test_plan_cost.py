"""One bank plan reads each item's facts once (#4095).

A family of 5 with about 110 stacks each used to open a database connection
per gear stack, and `_plan_bank` asks the item plan twice (the leaves, then
the routes) and the route judge asks the policy again. Measured on this
clone with cProfile, one such plan took 3.0 s of CPU and stood in for the
130 to 260 s stage: the dearest lines were equipscore._int (188),
equipscore._singles (625) and equipscore._pairs (691), under wanted_by.
The wall of it is the connections, about five reads per stack.

The plan with the shared reads must be the same plan, field by field. The
test pins the number of reads, not the seconds.
"""

from __future__ import annotations

import ast
import contextlib
import dataclasses
import logging
import pathlib
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import armory
import boundgear
import equipscore
import gearscore
import itemplan
import itemplan_reads
import itemplan_route
import itemplan_shadow
import lootpolicy

HERE = pathlib.Path(__file__).resolve().parents[1]
BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")
BOOK = armory.ItemBook.load(str(HERE))
NAMES = ("Brakk", "Haggo", "Ot", "Uzza", "Zrog")
PER = 110
GEAR = 59
WORN_SLOTS = {1: 0, 3: 2, 5: 4, 6: 5, 7: 6, 8: 7, 9: 8, 10: 9, 16: 14, 2: 1}
PROTECTION = "12666,12753,12764,12803,12804,12809,12818"
SKILLS = "43,44,54,55,413,414,415,433,293"

WANTED = (
    "_PLAN_READS",
    "_PlanReads",
    "_plan_cache",
    "_prime_plan_item_reads",
    "_EPIC_FACTS_SQL",
    "_SCORED_GEAR_SQL",
    "_BANKED_SCORED_GEAR_SQL",
    "_FAMILY_ENCHANTERS_SQL",
    "_fetch_epic_facts",
    "_fetch_scored_gear",
    "_expected_auction_copper",
    "_shared_auction_prices",
    "_family_enchanters",
    "_rare_wanted_by",
    "_policy_verdict",
    "_loot_route",
)


class _MysqlError(Exception):
    def __init__(self, *args):
        super().__init__(*args)
        self.args = args


def _piece(holder, guid, inv, *, slot=None, level=50, enchant=0, extra=0, quality=2):
    return {
        "holder": holder,
        "equipment_slot": slot,
        "item_guid": guid,
        "entry": 20000 + guid,
        "name": "Piece %d" % guid,
        "quality": quality,
        "item_level": level,
        "required_level": 40,
        "item_class": 4,
        "item_subclass": 4,
        "subclass": 4,
        "inventory_type": inv,
        "allowable_class": -1,
        "allowable_race": -1,
        "required_skill": 0,
        "required_skill_rank": 0,
        "required_spell": 0,
        "required_reputation": 0,
        "max_count": 0,
        "item_flags": 0,
        "armor": 300 + guid % 50,
        "block": 0,
        "dmg_min1": 0,
        "dmg_max1": 0,
        "delay": 0,
        "stat_type1": 4,
        "stat_value1": 5 + guid % 7 + extra,
        "stat_type2": 7,
        "stat_value2": 4 + guid % 5,
        "stat_type3": 3,
        "stat_value3": guid % 3,
        "random_property_id": 0,
        "enchantments": ("%d 0 0 " % enchant) + "0 0 0 " * 11,
        "bonding": 2,
        "instance_flags": 0,
        "disenchant_id": 49,
        "disenchant_skill": 1,
        "sell_price": 800,
        "spellid_1": 0,
        "spelltrigger_1": 0,
        "count": 1,
        "quest_item": False,
        "holder_class": 1,
        "holder_level": 60,
        "quest_needed": False,
    }


def _other(holder, guid, item_class, quality, name, sell=0):
    return {
        "holder": holder,
        "item_guid": guid,
        "entry": 30000 + guid,
        "name": name,
        "quality": quality,
        "item_class": item_class,
        "item_subclass": 0,
        "subclass": 0,
        "count": 1,
        "sell_price": sell,
        "quest_item": item_class == 12,
        "bonding": 0,
        "required_level": 0,
        "item_level": 1,
        "inventory_type": 0,
        "allowable_class": -1,
        "instance_flags": 0,
        "disenchant_id": 0,
        "disenchant_skill": 0,
        "holder_class": 1,
        "holder_level": 60,
        "quest_needed": item_class == 12,
    }


def _bag_row(name, guid, n, invs):
    if n < GEAR:
        return _piece(
            name,
            guid,
            invs[n % len(invs)],
            level=45 + n % 15,
            extra=20 if n % 4 == 0 else 0,
            quality=2 if n < 50 else 3,
        )
    if n < GEAR + 19:
        return _other(name, guid, 12, 1, "Quest Item")
    if n < GEAR + 19 + 16:
        return _other(name, guid, 9, 2, "Recipe")
    if n < GEAR + 19 + 16 + 7:
        return _other(name, guid, 0, 1, "Food")
    if n < GEAR + 19 + 16 + 7 + 5:
        return _other(name, guid, 15, 2, "Darkmoon Card")
    return _other(name, guid, 7, 1, "Cloth", sell=400)


def _family():
    rows, gear, wearers = [], [], []
    guid = 1
    invs = list(WORN_SLOTS)
    for name in NAMES:
        wearers.append(
            {
                "name": name,
                "class_id": 1,
                "level": 60,
                "race": 2,
                "talent_spells": PROTECTION,
                "target_tree": "",
                "skills": SKILLS,
            }
        )
        for inv, slot in WORN_SLOTS.items():
            gear.append(_piece(name, guid, inv, slot=slot, enchant=1043))
            guid += 1
        for n in range(PER):
            row = _bag_row(name, guid, n, invs)
            if n < GEAR:
                gear.append(dict(row, equipment_slot=None))
            rows.append(row)
            guid += 1
    return rows, gear, wearers


def _template(row):
    return {
        "bonding": row.get("bonding", 0),
        "subclass": row.get("subclass", 0),
        "req_level": row.get("required_level", 0),
        "item_level": row.get("item_level", 1),
        "item_class": row.get("item_class", 0),
        "fire_res": 0,
        "container_slots": 0,
        "required_skill_rank": 0,
        "disenchant_id": row.get("disenchant_id", 0),
        "disenchant_skill": row.get("disenchant_skill", 0),
        "required_skill": 0,
        "allowable_class": row.get("allowable_class", -1),
        "spell_id": 0,
        "stats": {},
    }


def _load(facts, gear_rows):
    """The bridge's plan reads, exec'd alone so the test never imports bridge."""
    tree = ast.parse(BRIDGE)
    nodes = []
    found = set()
    for node in tree.body:
        names = []
        if isinstance(node, ast.Assign):
            names = [t.id for t in node.targets if isinstance(t, ast.Name)]
        elif isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names = [node.name]
        if any(name in WANTED for name in names):
            nodes.append(node)
            found.update(n for n in names if n in WANTED)
    missing = [name for name in WANTED if name not in found]
    if missing:
        raise AssertionError("bridge is missing %s" % ", ".join(missing))
    module = ast.Module(body=nodes, type_ignores=[])
    ast.fix_missing_locations(module)
    connects = []

    class Cursor:
        def __init__(self, owner):
            self.owner = owner
            self.sql = ""
            self.params = ()

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def execute(self, sql, params=None):
            self.sql = sql
            self.params = params or ()
            self.owner.queries.append(sql)

        def fetchall(self):
            return _answer(self.sql, self.params, facts, gear_rows)

        def fetchone(self):
            rows = self.fetchall()
            return rows[0] if rows else None

    class Conn:
        def __init__(self):
            self.queries = []

        def __enter__(self):
            connects.append(self)
            return self

        def __exit__(self, *_exc):
            return False

        def cursor(self):
            return Cursor(self)

    ns = {
        "threading": threading,
        "logging": logging,
        "bag_pressure": __import__("bag_pressure"),
        "boundgear": boundgear,
        "equipscore": equipscore,
        "lootpolicy": lootpolicy,
        "itemplan": itemplan,
        "itemplan_reads": itemplan_reads,
        "pymysql": SimpleNamespace(err=SimpleNamespace(MySQLError=_MysqlError)),
        "log": logging.getLogger("plan-cost"),
        "_connect": Conn,
        "_guild_classes": lambda: frozenset({1}),
        "_guild_wearers": lambda: (
            wearers_box[0],
            [r for r in gear_rows if r.get("equipment_slot") is not None],
        ),
        "_jev_item_book": lambda: BOOK,
        "_names_in_reach": lambda holder, names: tuple(names),
        "_failed_listing_count": lambda row: 0,
        "_carried_copies": lambda holder, row: None,
    }
    wearers_box = [None]
    exec(compile(module, "bridge.py", "exec"), ns)
    ns["connects"] = connects
    ns["wearers_box"] = wearers_box
    return ns


def _answer(sql, params, facts, gear_rows):
    if "DisenchantID" in sql and "ii.guid IN" in sql:
        ids = [int(p) for p in list(params)[:-1]]
        return [facts[i] for i in ids if i in facts]
    if "InventoryType IN" in sql:
        want = {str(p) for p in params}
        return [r for r in gear_rows if str(r.get("holder")) in want]
    if "SELECT race FROM characters" in sql:
        return [{"race": 2}]
    return []


def _kind(conn):
    text = "\n".join(conn.queries)
    if "DisenchantID" in text:
        return "epic"
    if "InventoryType IN" in text:
        return "gear"
    if "s.skill = 333" in text:
        return "enchanters"
    if "auctionhouse" in text or "SELECT race FROM characters" in text:
        return "auction"
    return "other"


def _counts(connects):
    out = {"epic": 0, "gear": 0, "enchanters": 0, "auction": 0, "other": 0}
    for conn in connects:
        out[_kind(conn)] += 1
    return out


def _clear_memos():
    for memo in (
        equipscore._VALUES,
        equipscore._DRIVE_SCORES,
        gearscore._ROW_STATS,
        gearscore._SCORES,
    ):
        memo.clear()


class OnePlanReadsEachItemOnce(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows, cls.gear, cls.wearers = _family()
        cls.facts = {int(r["item_guid"]): r for r in cls.rows}
        cls.ns = _load(cls.facts, cls.gear)
        cls.gear_items = sum(1 for r in cls.rows if r["item_class"] == 4)

    def _run(self, shared):
        ns = self.ns
        ns["connects"].clear()
        ns["wearers_box"][0] = self.wearers
        _clear_memos()
        singles = {"n": 0}
        wanted = {"n": 0}
        real_singles = equipscore._singles
        real_wanted = equipscore.wanted_by

        def count_singles(*args, **kwargs):
            singles["n"] += 1
            return real_singles(*args, **kwargs)

        def count_wanted(*args, **kwargs):
            wanted["n"] += 1
            return real_wanted(*args, **kwargs)

        equipscore._singles = count_singles
        equipscore.wanted_by = count_wanted
        try:
            plan, routed = self._one_plan(shared)
        finally:
            equipscore._singles = real_singles
            equipscore.wanted_by = real_wanted
        return {
            "plan": tuple(dataclasses.asdict(d) for d in plan.decisions),
            "moves": tuple(dataclasses.asdict(m) for m in routed.moves),
            "held": tuple(dataclasses.asdict(h) for h in routed.held),
            "reads": _counts(ns["connects"]),
            "singles": singles["n"],
            "wanted": wanted["n"],
        }

    def _extras(self, templates, soul):
        ns = self.ns
        return itemplan_shadow.Extras(
            open_quest_items={n: frozenset() for n in NAMES},
            templates=templates,
            fire_gear=frozenset(),
            class_reagents={n: {} for n in NAMES},
            instance_soulbound=soul,
            guild_free={("Fam", 0): 98, ("Fam", 1): 98},
            bank_free={n: 20 for n in NAMES},
            guild_class_members=tuple((n, 1, 60, True) for n in NAMES),
            family_skills={n: () for n in NAMES},
            guild_roster=(),
            guild_crafters=(),
            fishers=frozenset(),
            failed_listings={},
            known_spells={n: frozenset() for n in NAMES},
            worn_bags={n: (16, 16, 16, 16) for n in NAMES},
            loot_route=ns["_loot_route"],
            unread={},
        )

    def _shadow(self, rows, gear_rows, extras):
        return itemplan_shadow.shadow(
            list(NAMES),
            "Fam",
            rows,
            {n: 2 for n in NAMES},
            gear_rows=gear_rows,
            worn_rows=[{"name": n, "class_id": 1, "level": 60} for n in NAMES],
            extras=extras,
        )

    def _routes(self, report, rows, gear_rows, templates, soul):
        ns = self.ns
        stacks = itemplan_shadow.build_stacks(rows, gear_rows, templates, soul)
        pairs = list(zip(stacks, rows, strict=True))
        guids = sorted({int(r["item_guid"]) for _s, r in pairs if r.get("item_guid")})
        ns["_fetch_epic_facts"](guids)
        classes = frozenset({1})

        def judge(row, holder):
            fact = self.facts.get(int(row.get("item_guid") or 0))
            if fact is None:
                return lootpolicy.Verdict(
                    lootpolicy.HOLD, "its facts could not be read"
                )
            return ns["_policy_verdict"](holder, fact, classes)

        routed = itemplan_route.routes_for(report.plan, pairs, judge)
        return report.plan, routed

    def _one_plan(self, shared):
        """What `_plan_bank` asks: two item plans, then the route judge."""
        ns = self.ns
        rows = self.rows
        gear_rows = [r for r in self.gear if r.get("equipment_slot") is None]
        templates = {int(r["entry"]): _template(r) for r in rows}
        soul = {int(r["item_guid"]): False for r in rows}
        context = ns["_PlanReads"]() if shared else contextlib.nullcontext()
        with context:
            ns["_prime_plan_item_reads"](list(NAMES), rows)
            ns["_fetch_scored_gear"](list(NAMES))
            extras = self._extras(templates, soul)
            # The leaves and routes each plan with the same inputs.
            self._shadow(rows, gear_rows, extras)
            report = self._shadow(rows, gear_rows, extras)
            return self._routes(report, rows, gear_rows, templates, soul)

    def test_the_shared_plan_matches_and_reads_once(self):
        cold = self._run(False)
        warm = self._run(True)
        self.assertEqual(warm["plan"], cold["plan"])
        self.assertEqual(warm["moves"], cold["moves"])
        self.assertEqual(warm["held"], cold["held"])
        self.assertGreater(cold["reads"]["epic"], self.gear_items, cold["reads"])
        self.assertGreater(cold["reads"]["gear"], self.gear_items, cold["reads"])
        self.assertEqual(warm["reads"]["epic"], 1, warm["reads"])
        self.assertEqual(warm["reads"]["gear"], 1, warm["reads"])
        self.assertLessEqual(warm["reads"]["auction"], len(NAMES), warm["reads"])
        self.assertLessEqual(warm["reads"]["enchanters"], len(NAMES), warm["reads"])
        self.assertLess(warm["wanted"], cold["wanted"])
        self.assertLessEqual(warm["wanted"], self.gear_items)
        self.assertLess(warm["singles"], cold["singles"] / 2)


class RareReadCache(unittest.TestCase):
    def test_failed_read_retries_and_holder_misses_do_not_hide_the_piece(self):
        row = _piece("Brakk", 9, 5)
        ns = _load({9: row}, [row])
        wearers = [{"name": "Haggo"}]
        ns["_guild_wearers"] = mock.Mock(
            side_effect=[OSError("read failed"), (wearers, [])]
        )
        with (
            ns["_PlanReads"](),
            mock.patch.object(
                equipscore, "wanted_by", return_value=("Haggo",)
            ) as judge,
        ):
            # The fixture only has guid 9 for Brakk. A missing holder must not
            # poison the later lookup for the actual holder.
            self.assertIsNone(ns["_rare_wanted_by"]("Haggo", row))
            self.assertIsNone(ns["_plan_cache"]()["wanted"][("Haggo", 9)])
            self.assertIsNone(ns["_rare_wanted_by"]("Brakk", row))
            self.assertNotIn(("Brakk", 9), ns["_plan_cache"]()["wanted"])
            # The second read succeeds and the judge's fixture answer is reused.
            self.assertEqual(("Haggo",), ns["_rare_wanted_by"]("Brakk", row))
            self.assertEqual(("Haggo",), ns["_rare_wanted_by"]("Brakk", row))
            self.assertIsNone(ns["_rare_wanted_by"]("Haggo", row))
        self.assertEqual(2, ns["_guild_wearers"].call_count)
        judge.assert_called_once_with(
            row, wearers, [], BOOK, settled=not boundgear.special(row, BOOK)
        )


class FailedSharedReadsKeepItems(unittest.TestCase):
    def test_each_failed_shared_read_preserves_a_kept_piece(self):
        cases = (
            ("facts", "DisenchantID", lootpolicy.UPGRADE),
            ("gear", "InventoryType IN", lootpolicy.UPGRADE),
            ("prices", "FROM overseer_auction_history", lootpolicy.BANK_OR_AUCTION),
            ("enchanters", "s.skill = 333", lootpolicy.BANK_OR_AUCTION),
        )
        for kind, query, good_route in cases:
            with self.subTest(read=kind):
                self._assert_kept_after_failed_read(kind, query, good_route)

    def _assert_kept_after_failed_read(self, kind, query, good_route):
        row = _piece("Brakk", 9, 5)
        other = _piece("Brakk", 10, 5)
        facts = {9: row, 10: other}
        # Haggo has an empty chest slot for the upgrade cases, and a much
        # stronger worn chest for the price and enchanter cases.
        gear = [row, other]
        if good_route == lootpolicy.BANK_OR_AUCTION:
            gear.append(_piece("Haggo", 11, 5, slot=4, level=60, extra=1000))
        ns = _load(facts, gear)
        ns["wearers_box"][0] = [
            dict(
                name="Haggo",
                class_id=1,
                level=60,
                race=2,
                talent_spells=PROTECTION,
                target_tree="",
                skills=SKILLS,
            )
        ]
        answer = _answer
        failures = []

        def read(sql, params, facts, gear_rows):
            if query in sql and not failures and fail:
                failures.append(kind)
                raise OSError("shared %s read unavailable" % kind)
            if "FROM overseer_auction_history" in sql:
                if kind == "prices":
                    # A 20,000 copper sale exceeds the trash ceiling.
                    return [
                        dict(
                            house=2,
                            item_entry=e,
                            item_count=1,
                            price_paid=20000,
                            outcome="sold",
                        )
                        for e in params
                    ]
                return []
            if "s.skill = 333" in sql:
                # The upgrades and expensive piece must be kept even with a
                # qualified enchanter. The enchanter case uses a cheap piece
                # and insufficient skill, so a fabricated qualified answer
                # would break down the piece. An empty list also keeps it.
                return [{"name": "Haggo", "skill": 0 if kind == "enchanters" else 300}]
            return answer(sql, params, facts, gear_rows)

        routes = []

        def loot_route(holder, guid):
            route = ns["_loot_route"](holder, guid)
            routes.append(route)
            return route

        with mock.patch(__name__ + "._answer", side_effect=read):
            for fail in (False, True):
                with ns["_PlanReads"]():
                    # The item-facts row exercises the policy's first
                    # lookup; the price row exercises a primed batch.
                    if kind != "facts":
                        ns["_prime_plan_item_reads"](["Brakk"], [row, other])
                    routes.clear()
                    stacks = itemplan_shadow.build_stacks(
                        [row], [row], {row["entry"]: _template(row)}, {9: False}
                    )
                    member = itemplan.Member(
                        "Brakk", "Fam", 60, 1, skills=((333, 300, 300),)
                    )
                    context = itemplan.Context(
                        open_quest_items={"Brakk": frozenset()},
                        gear_verdict={("Brakk", row["entry"]): "not better"},
                        fire_gear=frozenset(),
                        guild_free={("Fam", itemplan.GUILD_TAB_GEAR): 1},
                        loot_route=loot_route,
                    )
                    plan = itemplan.plan(stacks, [member], context)
                    self.assertEqual(1, len(plan.decisions))
                    self.assertNotIn(
                        plan.decisions[0].route,
                        (itemplan.DISENCHANT, itemplan.SELL_VENDOR),
                    )
                    self.assertTrue(routes)
                    if not fail:
                        # The fixture upgrade or the bankable green is
                        # kept when every read succeeds.
                        self.assertEqual([good_route], routes)
                    else:
                        self.assertEqual([kind], failures)
                        for route in routes:
                            self.assertNotIn(
                                route, (lootpolicy.DISENCHANT, lootpolicy.VENDOR)
                            )
                        # A raised read error must not be cached as success:
                        # the next lookup should see the real upgrade. This
                        # is an OSError, not a missing-schema MySQL response.
                        if kind in ("facts", "gear"):
                            self.assertEqual(good_route, ns["_loot_route"]("Brakk", 9))


if __name__ == "__main__":
    unittest.main()
