"""The avoided-zone contract reads the zone the realm actually stores (#4062).

The merged bridge asked the characters table for `zone_id`. The realm's
characters table names that column `zone` - the corps read in bridge.py
(`_CORPS_MEMBERS_SQL`) already aliases it, `c.zone AS zone_id` - and the
live bridge logged 1054 and said it granted `new rpg` as before on the
morning after #4094 shipped. So the fail-open answered every real lookup
with an empty map, `goals.life_strategies` saw `zone_id=0`, and the
contract never fired: a member stood in its death zone with the wander
strategy on, dying the idle deaths (no job, no quest aim, no travel
target) the ticket's three units all show.

This file is the schema-backed regression. The fake database below serves
the realm's characters columns - `zone` among them and `zone_id` NOT - so
a lookup that names the wrong column fails the way the live one does,
with the driver's 1054. It then drives the real `_member_zones` lookup and
the real `_give_them_a_life` pass end-to-end, with only the database and
the roster reads stubbed, the pattern test_questers_bridge established:

  * the head, standing in its avoided zone under an active memo, must get
    `nc -new rpg` and no `nc +new rpg` - withheld, with the retreat and
    the level walk left on as the escape;
  * with no memo, or standing outside the memo's zones, the grant stands -
    the lookup drives the withhold, not something blunter;
  * a NULL zone still fails open, which is the safe direction.

The stub driver matters: the fresh bridge copy is bound to it, so the 1054
the fake raises is the class the code's own error handling sees.
"""

import json
import pathlib
import re
import sys
import time
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import

HERE = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

import deathavoid  # noqa: E402  (the repo root goes on sys.path above)
import goals  # noqa: E402

# The realm characters table's columns, so the fake can refuse a query the
# way MySQL refuses a query. The list is the stock schema the worldserver
# itself runs on: the columns the repo's own reads name (name, guid, race,
# class, level, money from the corps and member reads; map and zone, which
# those reads alias as map_id and zone_id) plus the position columns the
# snapshot joins against. Deliberately absent: zone_id. That absence IS the
# regression - the merged bridge selected it and the live realm answered
# 1054 every time.
CHARACTERS_COLUMNS = frozenset(
    {
        "guid",
        "account",
        "name",
        "race",
        "class",
        "level",
        "money",
        "map",
        "zone",
        "position_x",
        "position_y",
        "position_z",
    }
)
# The bridge memo store's columns (_memo_read, _memo_upsert).
MEMO_COLUMNS = frozenset({"kind", "subject", "value", "since", "expires"})

FROM = re.compile(r"\bFROM\s+([A-Za-z_][A-Za-z0-9_]*)")
ALIAS = re.compile(r"\s+AS\s+\w+\s*$", re.IGNORECASE)
_COND_EQ = re.compile(r"^(\w+)\s*=\s*%s$")
_COND_GT = re.compile(r"^(\w+)\s*>\s*%s$")

MORWICK_ZONE = 28  # Western Plaguelands, the ticket's Morwick row
GORRK_ZONE = 4  # Blasted Lands, the ticket's Gorrk row
NOT_THEIR_ZONE = 33  # Stranglethorn, Mirra's - nobody here stands in it


def _tables(*, memo=None, morwick_zone=MORWICK_ZONE):
    """The two tables the life pass reads, with this test's rows in them."""
    return {
        "characters": (
            CHARACTERS_COLUMNS,
            [
                {"guid": 1, "name": "Morwick", "zone": morwick_zone},
                {"guid": 2, "name": "Gorrk", "zone": GORRK_ZONE},
            ],
        ),
        "overseer_bridge_memo": (
            MEMO_COLUMNS,
            [
                {
                    "kind": deathavoid.KIND,
                    "subject": name,
                    "value": json.dumps({"zones": list(zones)}),
                    "since": 1000.0,
                    "expires": time.time() + deathavoid.KEEP_SECONDS,
                }
                for name, zones in sorted((memo or {}).items())
            ],
        ),
    }


class _SchemaCursor:
    """Answers the two query shapes the life pass reads, or 1054.

    The point of the fake is the column check, not the SQL: a field the
    table does not have raises exactly what the live realm raised - the
    driver's "Unknown column ... in 'field list'" as OperationalError 1054 -
    and a field it does have is projected off real rows. The WHERE shapes
    are the only two these reads use, spelled the way the code spells them:
    `name IN (%s,%s)` and `kind=%s AND expires > %s`.
    """

    def __init__(self, tables):
        self._tables = tables
        self._rows = []

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, sql, args=()):
        found = FROM.search(sql)
        if found is None:
            raise AssertionError("the regression does not model this query: %s" % sql)
        columns, rows = self._tables[found.group(1)]
        fields = sql[sql.index("SELECT") + len("SELECT") : found.start()]
        wanted = []
        for field in fields.split(","):
            field = ALIAS.sub("", field.strip()).strip()
            if field not in columns:
                raise PYMYSQL.err.OperationalError(
                    1054, "Unknown column '%s' in 'field list'" % field
                )
            wanted.append(field)
        self._rows = [
            {name: row.get(name) for name in wanted}
            for row in rows
            if self._keeps(sql, list(args), row)
        ]

    def _keeps(self, sql, args, row):
        where = sql[FROM.search(sql).end() :]
        where = where[where.index("WHERE") + len("WHERE") :]
        if " IN (" in where:
            column = where[: where.index(" IN ")].split()[-1]
            return row.get(column) in args
        for condition in where.split(" AND "):
            equals = _COND_EQ.match(condition.strip())
            greater = _COND_GT.match(condition.strip())
            if equals:
                if row.get(equals.group(1)) != args.pop(0):
                    return False
            elif greater:
                if not (row.get(greater.group(1), 0) > args.pop(0)):
                    return False
        return True

    def fetchall(self):
        return self._rows


class _SchemaDb:
    """One connection to the fake, handed out the way _connect hands out."""

    def __init__(self, tables):
        self._tables = tables

    class _Conn:
        def __init__(self, tables):
            self._tables = tables

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def cursor(self):
            return _SchemaCursor(self._tables)

    def connect(self):
        return self._Conn(self._tables)


def _import_bridge():
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    return fresh_import("bridge", discord=stub, pymysql=PYMYSQL)


BRIDGE = _import_bridge()


class LifePass:
    """The real life pass with only its reads stubbed, and what it wrote."""

    def __init__(self, tables, head="Morwick"):
        self.tables = tables
        self.head = head
        self.written = []

    def _write(self, command):
        self.written.append((command.target_name, command.command))

    def run(self):
        with mock.patch.multiple(
            BRIDGE,
            _connect=lambda: _SchemaDb(self.tables).connect(),
            _bot_held_names=lambda names: list(names),
            _head_now=lambda: self.head,
            _aimed_names=lambda: set(),
            _travelling_names=lambda: set(),
            _standing_jobs=lambda: {},
            _roster_leads=lambda: set(),
            _members_inside_instance=lambda names: frozenset(),
            _insert_command=self._write,
        ):
            BRIDGE._give_them_a_life(["Morwick", "Gorrk"])
        return self

    def commands(self, name):
        return [command for who, command in self.written if who == name]


class TheRuntimeLookup(unittest.TestCase):
    def test_the_lookup_maps_the_realm_zone_column(self):
        """#4062: `characters.zone` is the column, so the lookup returns the
        member's real zone instead of the fail-open's empty map."""
        database = _SchemaDb(_tables())
        with mock.patch.object(BRIDGE, "_connect", database.connect):
            self.assertEqual(
                {"Morwick": MORWICK_ZONE, "Gorrk": GORRK_ZONE},
                BRIDGE._member_zones(["Morwick", "Gorrk"]),
            )


class TheLifePassWithholdsInsideTheAvoidedZone(unittest.TestCase):
    def test_a_looper_standing_in_its_avoided_zone_loses_the_wander(self):
        """#4062: the head stands in zone 28 under an active memo for zone
        28. The pass must take `new rpg` off, and leave the retreat and the
        level walk on as the escape that carries it out."""
        run = LifePass(_tables(memo={"Morwick": [MORWICK_ZONE]})).run()
        commands = run.commands("Morwick")
        self.assertNotIn(goals.LIFE_STRATEGY, commands)
        self.assertIn(goals.NEGATE_LIFE_STRATEGY, commands)
        self.assertIn(goals.RETREAT_STRATEGY, commands)
        self.assertIn("nc +grind", commands)

    def test_the_grant_stands_when_no_zone_is_avoided(self):
        run = LifePass(_tables()).run()
        commands = run.commands("Morwick")
        self.assertIn(goals.LIFE_STRATEGY, commands)
        self.assertNotIn(goals.NEGATE_LIFE_STRATEGY, commands)

    def test_the_grant_stands_outside_the_avoided_zones(self):
        """The memo names zone 33 - Mirra's, from the same ticket - while
        this member stands in 28. The refusal is per zone, not per member."""
        run = LifePass(_tables(memo={"Morwick": [NOT_THEIR_ZONE]})).run()
        commands = run.commands("Morwick")
        self.assertIn(goals.LIFE_STRATEGY, commands)
        self.assertNotIn(goals.NEGATE_LIFE_STRATEGY, commands)

    def test_a_member_with_no_zone_recorded_fails_open(self):
        """A NULL zone reads as 0 at the seam, and 0 avoids nothing: the
        contract must not become a blanket refusal on an unreadable row."""
        run = LifePass(
            _tables(memo={"Morwick": [MORWICK_ZONE]}, morwick_zone=None)
        ).run()
        commands = run.commands("Morwick")
        self.assertIn(goals.LIFE_STRATEGY, commands)
        self.assertNotIn(goals.NEGATE_LIFE_STRATEGY, commands)


if __name__ == "__main__":
    unittest.main()
