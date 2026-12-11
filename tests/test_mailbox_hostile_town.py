"""A mailbox in a town of the other side is not where a member collects its mail.

Measured on wow-dev 2026-12-09 between 21:55 and 22:28 UTC. The mail passes
aim a taker at the nearest mailbox on its map by straight-line yards alone
(`_nearest_mailbox`), with no thought for whose town the box stands in:

    21:55:59 town slot: mail takes the traveller Jug for
             'at:1:-3618.4,-4437.9,13.5'; the column was free
    22:17:31 mail (individual): each taker walks to its own mailbox ... Oz at
             at:0:-3794.0,-838.6,9.5 (0 written); Uzza at
             at:0:-3794.0,-838.6,9.5 (1 written); Zrog at
             at:0:-4845.8,-879.3,501.6 (0 written) ...

Jug is an orc and the box at (-3618.4, -4437.9) is Theramore's; Uzza and Oz are
trolls and (-3794.0, -838.6) is Menethil Harbor's; Zrog is an orc and
(-4845.8, -879.3) is Ironforge's. Each walk ends at the guards. Meanwhile the
leader holds or the members split, and the health endpoint reads the Jug
family "Walking to Everlook (Winterspring) on a town errand" and the Zug
family "Working its quests, waiting for to get there" for hours.

The town NPC rows below are the realm's own (`creature` with an npcflag
within 60 yards of each box, their faction template's EnemyGroup; a holiday
NPC with no side reads 0).
"""

import ast
import pathlib
import types
import unittest

import travel

BRIDGE = (pathlib.Path(__file__).resolve().parents[1] / "bridge.py").read_text(
    encoding="utf-8"
)

THERAMORE = [12, 12, 4, 4, 4, 4, 4, 4, 4, 4, 0, 0, 0]
MENETHIL = [4] * 19 + [0, 0]
IRONFORGE = [4, 12, 4, 4, 4, 4] + [0] * 29
KARGATH = [2, 2, 2, 2, 2, 2, 2, 10, 2, 2, 2, 10, 2, 10, 2, 10] + [0] * 8 + [10]
EVERLOOK = [0] * 28
LIGHTS_HOPE = [0, 0, 0, 0, 10, 0, 0, 0, 4, 2] + [0] * 13 + [8] + [0] * 10
HAMMERFALL = [2] * 13 + [0, 0]

ORC, TROLL, HUMAN = 2, 8, 1


class TheTownAroundTheBox(unittest.TestCase):
    def test_a_horde_member_is_not_sent_into_an_alliance_town(self):
        self.assertTrue(travel.mailbox_in_hostile_town(THERAMORE, ORC))
        self.assertTrue(travel.mailbox_in_hostile_town(MENETHIL, TROLL))
        self.assertTrue(travel.mailbox_in_hostile_town(IRONFORGE, ORC))

    def test_an_alliance_member_is_not_sent_into_a_horde_town(self):
        self.assertTrue(travel.mailbox_in_hostile_town(HAMMERFALL, HUMAN))
        self.assertTrue(travel.mailbox_in_hostile_town(KARGATH, HUMAN))

    def test_its_own_side_s_town_is_fine(self):
        self.assertFalse(travel.mailbox_in_hostile_town(KARGATH, ORC))
        self.assertFalse(travel.mailbox_in_hostile_town(HAMMERFALL, TROLL))
        self.assertFalse(travel.mailbox_in_hostile_town(IRONFORGE, HUMAN))

    def test_a_neutral_town_is_fine_for_both_sides(self):
        for race in (ORC, HUMAN):
            self.assertFalse(travel.mailbox_in_hostile_town(EVERLOOK, race))
            # Light's Hope keeps a flight master of each side.
            self.assertFalse(travel.mailbox_in_hostile_town(LIGHTS_HOPE, race))

    def test_nothing_known_is_no_refusal(self):
        self.assertFalse(travel.mailbox_in_hostile_town([], ORC))
        self.assertFalse(travel.mailbox_in_hostile_town([None, None], ORC))
        self.assertFalse(travel.mailbox_in_hostile_town(THERAMORE, None))
        self.assertFalse(travel.mailbox_in_hostile_town(THERAMORE, 0))


def _function(name):
    for node in ast.parse(BRIDGE).body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError("bridge.py has no %s" % name)


def _constants(*names):
    out = {}
    for node in ast.parse(BRIDGE).body:
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.targets[0], ast.Name)
            and node.targets[0].id in names
        ):
            exec(compile(ast.Module(body=[node], type_ignores=[]), "b", "exec"), out)  # noqa: S102
    return out


class _Log:
    def __init__(self):
        self.lines = []

    def info(self, msg, *a, **k):
        self.lines.append(msg % a if a else msg)

    warning = exception = debug = info


class _Cursor:
    """Answers the mailbox read with `boxes` and each town read with the
    EnemyGroups of the box it is asked around."""

    def __init__(self, boxes, towns):
        self.boxes = boxes
        self.towns = towns
        self.calls = []
        self._last = []

    def execute(self, sql, params=()):
        self.calls.append((sql, params))
        if "gameobject" in sql:
            self._last = [dict(b) for b in self.boxes]
            return
        x_low = float(params[1])
        for box in self.boxes:
            if abs(float(box["x"]) - x_low - travel.MAILBOX_TOWN_YARDS) < 0.01:
                self._last = [{"enemy_group": g} for g in self.towns[box["x"]]]
                return
        self._last = []

    def fetchone(self):
        return self._last[0] if self._last else None

    def fetchall(self):
        return list(self._last)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _Conn:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _box(x, y, race, d2):
    return {"map_id": 1, "x": x, "y": y, "z": 10.0, "d2": d2, "race": race}


class TheNearestMailbox(unittest.TestCase):
    def nearest(self, cursor, name="Jug", skip=None):
        ns = _constants("_MAILBOX_SQL", "_MAILBOXES_SQL", "_MAILBOX_TOWN_SQL")
        log = _Log()
        ns.update(
            travel=travel,
            pymysql=types.SimpleNamespace(
                err=types.SimpleNamespace(MySQLError=RuntimeError)
            ),
            log=log,
            _connect=lambda: _Conn(cursor),
        )
        module = ast.Module(
            body=[_function("_mailbox_in_hostile_town"), _function("_nearest_mailbox")],
            type_ignores=[],
        )
        exec(compile(module, "bridge.py", "exec"), ns)  # noqa: S102
        return ns["_nearest_mailbox"](name, skip), log

    def test_jug_passes_theramore_for_the_next_box(self):
        theramore = _box(-3618.4, -4437.9, ORC, 2179.0**2)
        everlook = _box(6705.1, -4667.4, ORC, 9000.0**2)
        cursor = _Cursor([theramore, everlook], {-3618.4: THERAMORE, 6705.1: EVERLOOK})
        got, log = self.nearest(cursor)
        self.assertEqual(6705.1, got["x"])
        self.assertTrue(any("other side" in line for line in log.lines), log.lines)

    def test_its_own_town_s_box_is_still_the_nearest(self):
        kargath = _box(-6673.9, -2174.3, ORC, 100.0)
        cursor = _Cursor([kargath], {-6673.9: KARGATH})
        got, _ = self.nearest(cursor)
        self.assertEqual(-6673.9, got["x"])

    def test_only_hostile_boxes_is_none(self):
        theramore = _box(-3618.4, -4437.9, ORC, 100.0)
        cursor = _Cursor([theramore], {-3618.4: THERAMORE})
        got, _ = self.nearest(cursor)
        self.assertIsNone(got)

    def test_a_skip_still_passes_over(self):
        kargath = _box(-6673.9, -2174.3, ORC, 100.0)
        hammerfall = _box(-927.9, -3525.5, ORC, 400.0)
        cursor = _Cursor([kargath, hammerfall], {-6673.9: KARGATH, -927.9: HAMMERFALL})
        got, _ = self.nearest(cursor, skip=lambda row: row["x"] == -6673.9)
        self.assertEqual(-927.9, got["x"])

    def test_the_read_carries_the_race_and_the_town_read_names_a_side(self):
        sql = _constants("_MAILBOX_SQL")["_MAILBOX_SQL"]
        self.assertIn("s.race AS race", sql)
        town = _constants("_MAILBOX_TOWN_SQL")["_MAILBOX_TOWN_SQL"]
        self.assertIn("npcflag", town)
        self.assertIn("EnemyGroup", town)


if __name__ == "__main__":
    unittest.main()
