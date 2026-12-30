"""Grey quest-starter bag clearance at level cap (#3731).

Mod-overseer#2034 adds `allow:starter` on `destroy` rows and advertises
`overseer_build.destroy_starter = 'starter'`. This pins the bridge half:

  * `bag_pressure.grey_starter_sql` selects only level-cap (`>= 60`) unpriced
    (`SellPrice = 0`), uncommon-or-below (`Quality <= 2`), non-class
    (`AllowableClasses = 0`), general quest starters whose `QuestLevel` is in
    `1..47` (keeping scaling `<= 0`, `>= 48`, class quests, active-log quests,
    always-keep entries, priced items, rare+ items, and below-cap/unread
    holders).
  * `bag_pressure.destroy_candidates(..., allow_starter=...)` accepts non-class-12
    grey starters (class 4 BoP and class 15) ONLY by the explicit `grey_starter`
    flag (never by widening `item_class`), emits `allow:bound allow:starter` for
    equipment-class starters and `allow:starter` for class 12/15 starters, and
    emits nothing for grey starters when `allow_starter=False`.
  * `lootpolicy.decide` allows quality-2 zero-price grey starters through
    `_epic_blocks` only when `grey_starter` is enabled and no active quest holds
    the stack.
  * `bridge._destroy_released` enables `allow_starter` only when
    `overseer_build` advertises `destroy_starter = 'starter'`.
"""

import ast
import pathlib
import sqlite3
import types
import unittest

import bag_pressure
import fireplan
import item_plan
import lootpolicy

HERE = pathlib.Path(__file__).resolve().parents[1]
BRIDGE = (HERE / "bridge.py").read_text(encoding="utf-8")

HOLDER = 1
COLUMNS = (
    "RequiredItemId1",
    "RequiredItemId2",
    "RequiredItemId3",
    "RequiredItemId4",
    "RequiredItemId5",
    "RequiredItemId6",
    "ItemDrop1",
    "ItemDrop2",
    "ItemDrop3",
    "ItemDrop4",
    "StartItem",
)


class _StarterWorld:
    """In-memory SQLite tables matching the realm schema for grey_starter_sql."""

    def __init__(self, level=60):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("ATTACH DATABASE ':memory:' AS acore_world")
        cols = ", ".join(f"{c} INTEGER NOT NULL DEFAULT 0" for c in COLUMNS)
        self.db.executescript(
            "CREATE TABLE acore_world.item_template "
            "(entry INTEGER PRIMARY KEY, class INTEGER, startquest INTEGER, "
            "Quality INTEGER, SellPrice INTEGER);"
            "CREATE TABLE acore_world.quest_template "
            f"(ID INTEGER PRIMARY KEY, QuestLevel INTEGER NOT NULL DEFAULT 0, {cols});"
            "CREATE TABLE acore_world.quest_template_addon "
            "(ID INTEGER PRIMARY KEY, AllowableClasses INTEGER NOT NULL DEFAULT 0);"
            "CREATE TABLE item_instance "
            "(guid INTEGER PRIMARY KEY, owner_guid INTEGER, itemEntry INTEGER);"
            "CREATE TABLE character_inventory (guid INTEGER, item INTEGER PRIMARY KEY);"
            "CREATE TABLE character_queststatus (guid INTEGER, quest INTEGER, status INTEGER);"
            "CREATE TABLE characters (guid INTEGER PRIMARY KEY, level INTEGER);"
        )
        if level is not None:
            self.db.execute("INSERT INTO characters VALUES (?, ?)", (HOLDER, level))

    def carry(self, entry, *, item_class=12, starts=0, quality=1, price=0):
        self.db.execute(
            "INSERT INTO acore_world.item_template VALUES (?, ?, ?, ?, ?)",
            (entry, item_class, starts, quality, price),
        )
        self.db.execute(
            "INSERT INTO item_instance VALUES (?, ?, ?)", (entry, HOLDER, entry)
        )
        self.db.execute(
            "INSERT INTO character_inventory VALUES (?, ?)", (HOLDER, entry)
        )

    def quest(self, quest_id, *, quest_level=20, classes=0, **items):
        names = ["ID", "QuestLevel", *items]
        marks = ", ".join("?" * len(names))
        self.db.execute(
            f"INSERT INTO acore_world.quest_template ({', '.join(names)}) "  # noqa: S608
            f"VALUES ({marks})",
            (quest_id, quest_level, *items.values()),
        )
        if classes:
            self.db.execute(
                "INSERT INTO acore_world.quest_template_addon VALUES (?, ?)",
                (quest_id, classes),
            )

    def log(self, quest_id, status=1):
        self.db.execute(
            "INSERT INTO character_queststatus VALUES (?, ?, ?)",
            (HOLDER, quest_id, status),
        )

    def grey_starters(self, holder_expr="ci.guid"):
        sql = bag_pressure.grey_starter_sql(holder_expr)
        return dict(
            self.db.execute(
                f"SELECT ii.itemEntry, {sql} FROM character_inventory ci "  # noqa: S608
                "JOIN item_instance ii ON ii.guid = ci.item "
                "JOIN acore_world.item_template it ON it.entry = ii.itemEntry"
            ).fetchall()
        )


def _starter_row(**kw):
    base = dict(
        holder="Zug",
        item_guid=8101,
        count=1,
        entry=46875,
        name="Riding Training Pamphlet",
        quality=1,
        sell_price=0,
        item_class=12,
        bag_family=0,
        quest_item=1,
        grey_starter=1,
        reagent=0,
        profession_needed=False,
    )
    base.update(kw)
    return base


class GreyStarterSqlContract(unittest.TestCase):
    def test_releases_general_starters_up_to_47_across_classes_and_keeps_48_plus(self):
        w = _StarterWorld(level=60)
        self.addCleanup(w.db.close)
        # Approved grey starters: class 12 (ql 20, ql 47), class 4 BoP (ql 40, q 2), class 15 (ql 7)
        w.quest(14079, quest_level=20)
        w.carry(46875, item_class=12, starts=14079, quality=1, price=0)
        w.quest(4700, quest_level=47)
        w.carry(47001, item_class=12, starts=4700, quality=1, price=0)
        w.quest(635, quest_level=40)
        w.carry(4614, item_class=4, starts=635, quality=2, price=0)
        w.quest(9616, quest_level=7)
        w.carry(23910, item_class=15, starts=9616, quality=1, price=0)

        # Boundary kept: quest level 48 (Yeti Hide) and 50 (Williden's Journal)
        w.quest(7738, quest_level=48)
        w.carry(18972, item_class=12, starts=7738, quality=1, price=0)
        w.quest(3884, quest_level=50)
        w.carry(11116, item_class=12, starts=3884, quality=1, price=0)

        # Scaling quest (-1, Tome of Valor) and ql 0 -> never grey
        w.quest(1649, quest_level=-1, classes=2)
        w.carry(6776, item_class=12, starts=1649, quality=1, price=0)
        w.quest(9000, quest_level=0)
        w.carry(90001, item_class=12, starts=9000, quality=1, price=0)

        # Low-level class quest -> never grey-released
        w.quest(9001, quest_level=20, classes=2)
        w.carry(90002, item_class=12, starts=9001, quality=1, price=0)

        # Rare quality (3) and priced (>0) -> kept
        w.quest(9002, quest_level=20)
        w.carry(90003, item_class=12, starts=9002, quality=3, price=0)
        w.carry(90004, item_class=12, starts=9002, quality=1, price=5)

        # Always-keep entries even if given a low-level quest
        for keep_entry in (
            18987,
            12780,
            10454,
            fireplan.INCENDOSAUR_SCALE,
            fireplan.DARK_IRON_RESIDUE,
        ):
            w.carry(keep_entry, item_class=12, starts=14079, quality=1, price=0)

        # Unknown starter quest -> fails closed
        w.carry(90005, item_class=12, starts=999999, quality=1, price=0)

        got_ci = w.grey_starters("ci.guid")
        got_ii = w.grey_starters("ii.owner_guid")
        self.assertEqual(got_ci, got_ii)
        self.assertEqual(got_ci[46875], 1)
        self.assertEqual(got_ci[47001], 1)
        self.assertEqual(got_ci[4614], 1)
        self.assertEqual(got_ci[23910], 1)
        for kept in (
            18972,
            11116,
            6776,
            90001,
            90002,
            90003,
            90004,
            18987,
            12780,
            10454,
            fireplan.INCENDOSAUR_SCALE,
            fireplan.DARK_IRON_RESIDUE,
            90005,
        ):
            self.assertEqual(got_ci[kept], 0, f"entry {kept} must stay kept")

    def test_active_quest_in_log_holds_starter(self):
        w = _StarterWorld(level=60)
        self.addCleanup(w.db.close)
        w.quest(14079, quest_level=20)
        w.carry(46875, item_class=12, starts=14079, quality=1, price=0)
        w.log(14079, status=1)

        w.quest(4141, quest_level=20)
        w.carry(11018, item_class=12, starts=4141, quality=1, price=0)
        w.quest(5000, quest_level=60, RequiredItemId1=11018)
        w.log(5000, status=1)

        got = w.grey_starters()
        self.assertEqual(got[46875], 0)
        self.assertEqual(got[11018], 0)

    def test_below_level_cap_or_unread_level_fails_closed(self):
        for level in (59, 0, None):
            w = _StarterWorld(level=level)
            self.addCleanup(w.db.close)
            w.quest(14079, quest_level=20)
            w.carry(46875, item_class=12, starts=14079, quality=1, price=0)
            self.assertEqual(w.grey_starters()[46875], 0, f"level={level}")


class DestroyCandidatesAndCommandContract(unittest.TestCase):
    def test_disabled_by_default_emits_no_grey_starters(self):
        rows = [
            _starter_row(),
            _starter_row(item_guid=8102, entry=4614, item_class=4, quality=2),
            _starter_row(item_guid=8103, entry=23910, item_class=15, quality=1),
        ]
        self.assertEqual((), bag_pressure.destroy_candidates(rows))

    def test_enabled_emits_explicit_flags_without_widening_class(self):
        rows = [
            _starter_row(item_guid=8101, entry=46875, item_class=12, quality=1),
            _starter_row(item_guid=8102, entry=4614, item_class=4, quality=2),
            _starter_row(item_guid=8103, entry=23910, item_class=15, quality=1),
            # Non-starter class 4 and class 15 stay excluded even when allow_starter=True.
            _starter_row(
                item_guid=8104,
                entry=99001,
                item_class=4,
                quest_item=0,
                grey_starter=0,
            ),
            _starter_row(
                item_guid=8105,
                entry=99002,
                item_class=15,
                quest_item=0,
                grey_starter=0,
            ),
            # Ordinary released class-12 leftover still emits plain destroy.
            _starter_row(
                item_guid=8106,
                entry=11018,
                name="Un'Goro Soil",
                item_class=12,
                quest_item=0,
                grey_starter=0,
                count=5,
            ),
        ]
        got = bag_pressure.destroy_candidates(rows, allow_starter=True)
        cmds = {c.item_guid: bag_pressure.destroy_command(c) for c in got}
        self.assertEqual(
            cmds,
            {
                8101: "destroy guid:8101 count:1 allow:starter",
                8102: "destroy guid:8102 count:1 allow:bound allow:starter",
                8103: "destroy guid:8103 count:1 allow:starter",
                8106: "destroy guid:8106 count:5",
            },
        )
        for guid, cmd in cmds.items():
            self.assertEqual(item_plan.parse_request(cmd)[0], guid)

    def test_guards_hold_even_when_grey_starter_is_set(self):
        blocked = [
            _starter_row(item_guid=8201, entry=18987, name="Blackhand's Command"),
            _starter_row(item_guid=8202, name="Ace of Beasts"),
            _starter_row(item_guid=8203, sell_price=10),
            _starter_row(item_guid=8204, quality=3),
            _starter_row(item_guid=8205, reagent=1),
            _starter_row(item_guid=8206, profession_needed=True),
            _starter_row(item_guid=8207, name="Owner Relic"),
        ]
        self.assertEqual(
            (),
            bag_pressure.destroy_candidates(
                blocked, keep_names=("owner relic",), allow_starter=True
            ),
        )


class LootPolicyAllowsQualityTwoGreyStarters(unittest.TestCase):
    def _row(self, **kw):
        base = dict(
            holder="Zug",
            item_guid=8301,
            entry=4614,
            name="Pendant of Myzrael",
            quality=2,
            item_class=4,
            subclass=0,
            inventory_type=0,
            required_level=0,
            allowable_class=-1,
            bonding=1,
            instance_flags=1,
            sell_price=0,
            quest_needed=0,
            grey_starter=1,
            disenchant_id=0,
            holder_class=1,
            holder_level=60,
        )
        base.update(kw)
        return base

    def test_quality_two_grey_starters_allowed_only_when_callback_enabled(self):
        classes = frozenset({1, 5, 8, 11})

        def judge(r):
            return bool(r.get("grey_starter"))

        for row in (
            self._row(entry=4614, item_class=4, bonding=1, inventory_type=2),
            self._row(entry=7666, item_class=12, bonding=0, instance_flags=0),
        ):
            # Pre-roll (grey_starter=None): NOT VENDOR (unbound shelves; wearable bound holds).
            pre = lootpolicy.decide(row, classes)
            self.assertNotEqual(pre.route, lootpolicy.VENDOR)
            # Enabled: VENDOR (allows destroy, never guild deposit).
            post = lootpolicy.decide(row, classes, grey_starter=judge)
            self.assertEqual(post.route, lootpolicy.VENDOR)
            self.assertTrue(lootpolicy.allowed(post, "sell"))
            self.assertFalse(lootpolicy.allowed(post, lootpolicy.GUILD_DEPOSIT))

        # Active quest or unread quest_needed ALWAYS wins -> HOLD.
        self.assertEqual(
            lootpolicy.decide(
                self._row(quest_needed=1), classes, grey_starter=judge
            ).route,
            lootpolicy.HOLD,
        )
        self.assertEqual(
            lootpolicy.decide(
                self._row(quest_needed=None), classes, grey_starter=judge
            ).route,
            lootpolicy.HOLD,
        )
        # Rare (quality 3) or priced (>0) never released as grey starter.
        self.assertNotEqual(
            lootpolicy.decide(
                self._row(
                    entry=7666, item_class=12, bonding=0, instance_flags=0, quality=3
                ),
                classes,
                grey_starter=judge,
            ).route,
            lootpolicy.VENDOR,
        )
        self.assertNotEqual(
            lootpolicy.decide(
                self._row(
                    entry=7666,
                    item_class=12,
                    bonding=0,
                    instance_flags=0,
                    sell_price=50,
                ),
                classes,
                grey_starter=judge,
            ).route,
            lootpolicy.VENDOR,
        )


def _function(name):
    for node in ast.walk(ast.parse(BRIDGE)):
        if (
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name == name
        ):
            return node
    raise AssertionError(f"{name} not found in bridge.py")


def _run_destroy_released(rows, capability):
    import asyncio

    written = []
    logs = []

    async def _to_thread(fn, *a, **k):
        return fn(*a, **k)

    def _fetch():
        if isinstance(capability, Exception):
            raise capability
        return capability

    ns = {
        "asyncio": types.SimpleNamespace(to_thread=_to_thread),
        "bag_pressure": bag_pressure,
        "item_plan": item_plan,
        "log": types.SimpleNamespace(
            info=lambda m, *a: logs.append(m % a if a else m),
            warning=lambda m, *a: logs.append(m % a if a else m),
            exception=lambda m, *a: logs.append(m % a if a else m),
        ),
        "OWNER_KEEPS": (),
        "SELL_MEMORY_HOURS": 24,
        "_sell_attempts": lambda _h: [],
        "_fetch_module_destroy_starter": _fetch,
        "_insert_destroy": lambda c: (
            written.append(bag_pressure.destroy_command(c)) or 1
        ),
    }
    mod = ast.Module(body=[_function("_destroy_released")], type_ignores=[])
    exec(compile(mod, "bridge.py", "exec"), ns)  # noqa: S102
    asyncio.run(ns["_destroy_released"](None, rows))
    return written, logs


class BridgeCapabilityGate(unittest.TestCase):
    def test_bridge_gates_allow_starter_on_overseer_build_capability(self):
        rows = [
            _starter_row(item_guid=8401, entry=46875, item_class=12),
            _starter_row(item_guid=8402, entry=4614, item_class=4, quality=2),
        ]
        # Before the server rolls (empty, wrong value, or DB error): writes nothing.
        for cap in ("", "old", OSError("build table unreadable")):
            written, _ = _run_destroy_released(rows, cap)
            self.assertEqual(written, [], f"cap={cap!r}")

        # Once overseer_build reports destroy_starter = 'starter': writes both.
        written, _ = _run_destroy_released(rows, "starter")
        self.assertEqual(
            written,
            [
                "destroy guid:8401 count:1 allow:starter",
                "destroy guid:8402 count:1 allow:bound allow:starter",
            ],
        )

    def test_is_grey_starter_caches_for_five_minutes_and_never_caches_unread(self):
        clock = [100.0]
        calls = []
        replies = [None, OSError("db down"), "starter", ""]

        def _fetch():
            calls.append(clock[0])
            reply = replies.pop(0)
            if isinstance(reply, Exception):
                raise reply
            return reply

        class _FakeMySQLError(Exception):
            pass

        ns = {
            "bag_pressure": bag_pressure,
            "time": types.SimpleNamespace(monotonic=lambda: clock[0]),
            "pymysql": types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=_FakeMySQLError)
            ),
            "DESTROY_STARTER_CAPABILITY_SECONDS": 300.0,
            "_DESTROY_STARTER_CACHE": {"at": 0.0, "value": None},
            "_fetch_module_destroy_starter": _fetch,
        }
        mod = ast.Module(
            body=[
                _function("_cached_module_destroy_starter"),
                _function("_is_grey_starter"),
            ],
            type_ignores=[],
        )
        exec(compile(mod, "bridge.py", "exec"), ns)  # noqa: S102
        judge = ns["_is_grey_starter"]

        # Non-starter stack makes zero reads.
        self.assertFalse(judge({"grey_starter": 0}))
        self.assertEqual(len(calls), 0)

        # Unread answers (None, OSError) return False and are NOT cached.
        self.assertFalse(judge({"grey_starter": 1}))
        self.assertEqual(len(calls), 1)
        clock[0] = 101.0
        self.assertFalse(judge({"grey_starter": 1}))
        self.assertEqual(len(calls), 2)

        # Readable answer ("starter") is cached: two stacks make ONE read.
        clock[0] = 102.0
        self.assertTrue(judge({"grey_starter": 1}))
        clock[0] = 250.0
        self.assertTrue(judge({"grey_starter": 1}))
        self.assertEqual(len(calls), 3)

        # After 5 minutes (300s), cache expires and reads again.
        clock[0] = 402.0
        self.assertFalse(judge({"grey_starter": 1}))
        self.assertEqual(len(calls), 4)

    def test_bridge_wires_sql_and_capability_fact(self):
        self.assertIn("_DESTROY_STARTER_CAPABILITY_SQL", BRIDGE)
        self.assertIn("def _fetch_module_destroy_starter", BRIDGE)
        self.assertIn("def _cached_module_destroy_starter", BRIDGE)
        self.assertIn("bag_pressure.GREY_STARTER_SQL", BRIDGE)
        self.assertIn('bag_pressure.grey_starter_sql("ii.owner_guid")', BRIDGE)
        self.assertIn("_is_grey_starter", BRIDGE)


if __name__ == "__main__":
    unittest.main()
