"""The reads of the command log look up few rows (#4473).

The give read and the refused mail read asked by `created_at`, which no index
on their kind carries, so each looked up every row of its kind that was ever
written. They now also bound `updated_at`, the last column of
idx_kind_status_updated. The answered share read walked every share row of
every holder asked about; it now finds the shares refused inside the cap by
that index, and reads the history of those alone. The class trainer read
walked every class walk ever written, and the bank forecast's cast read every
applied cast; the first now names its sources and row ids as values, the
second bounds `updated_at` like the gives.

The bridge's own reads run here over SQLite, on a table with that index. The
expected answers come from the rules the reads state: a day of gives whatever
their status, a pending one too, the letters refused since their holder's last
logout (#2402), the shares questshare.backed_off() holds when it is given
every answer of the memory window, what the class trainer planner makes of the
rows of the one statement that read replaced, and the forecast's seven days of
applied casts by the guild's members. Times are Unix seconds.
"""

import json
import random
import re
import sqlite3
import unittest
from unittest import mock

import bankforecast
import classtrain
import modsource
import questshare
from test_guildsocial_bridge import bridge

HOUR = 3600
DAY = 24 * HOUR
NOW = 1_000 * DAY
REFUSED = '{"reason":"no mail with that id"}'


def as_sqlite(sql):
    """The bridge's MySQL in SQLite's words."""
    sql = sql.replace("INTERVAL %s HOUR", "%s * 3600")
    sql = sql.replace("INTERVAL %s DAY", "%s * 86400")
    sql = sql.replace("INTERVAL 30 DAY", str(30 * DAY))
    sql = sql.replace("INTERVAL 1 DAY", str(DAY))
    sql = sql.replace(
        "TIMESTAMPDIFF(MINUTE, created_at, NOW())", "(NOW() - created_at) / 60"
    )
    sql = sql.replace(
        "TIMESTAMPDIFF(SECOND, o.updated_at, NOW())", "NOW() - o.updated_at"
    )
    # SQLite takes a list of row values only as a VALUES table.
    sql = sql.replace("IN ((", "IN (VALUES (")
    return sql.replace("%s", "?")


class Cursor:
    """A cursor that takes the driver's placeholders and keeps each plan."""

    def __init__(self, db):
        self.db = db
        self.plans = []

    def execute(self, sql, args=()):
        sql, args = as_sqlite(sql), tuple(args)
        plan = self.db.execute("EXPLAIN QUERY PLAN " + sql, args).fetchall()
        self.plans.append(" | ".join(row["detail"] for row in plan))
        self.rows = self.db.execute(sql, args).fetchall()

    def fetchall(self):
        return self.rows

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class Connection:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class LogCase(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.row_factory = sqlite3.Row
        self.db.create_function("NOW", 0, lambda: NOW)
        self.db.create_function("UNIX_TIMESTAMP", 1, lambda at: at)
        self.db.create_function("FROM_UNIXTIME", 1, lambda at: at)
        self.db.create_function("JSON_UNQUOTE", 1, lambda value: value)
        self.db.create_function(
            "REGEXP",
            2,
            lambda pattern, text: (
                text is not None
                and re.search(pattern.replace("[[:space:]]", r"\s"), text) is not None
            ),
        )
        self.db.executescript(
            "CREATE TABLE overseer_command (id INTEGER PRIMARY KEY, target_name, "
            "target_arg DEFAULT '', command DEFAULT '', kind, source, status, "
            "detail DEFAULT '', result, created_at INTEGER, updated_at INTEGER);"
            "CREATE INDEX idx_kind_status_updated "
            "ON overseer_command (kind, status, updated_at);"
            "CREATE INDEX idx_source_created ON overseer_command (source, created_at);"
            "CREATE TABLE characters (name PRIMARY KEY, logout_time INTEGER);"
        )
        self.cursor = Cursor(self.db)

    def add(self, kind, holder, status, created, updated=None, **columns):
        row = dict(
            kind=kind,
            target_name=holder,
            status=status,
            created_at=created,
            updated_at=created if updated is None else updated,
            **columns,
        )
        self.db.execute(
            f"INSERT INTO overseer_command ({', '.join(row)}) "  # noqa: S608 - column names from this file
            f"VALUES ({', '.join('?' * len(row))})",
            tuple(row.values()),
        )


def command_statuses():
    """Every value of overseer_command.status, from the module's own SQL."""
    found = set()
    for path in modsource.glob(modsource.SQL_DIR, "*.sql"):
        for values in re.findall(
            r"ALTER TABLE `overseer_command`\s+MODIFY COLUMN `status`\s+ENUM\(([^)]*)\)",
            modsource.read(path),
        ):
            found |= set(re.findall(r"'(\w+)'", values))
    return found


class TheGiveRead(LogCase):
    def attempts(self, hours=24):
        with mock.patch.object(bridge, "_connect", lambda: Connection(self.cursor)):
            return bridge._give_attempts(hours)

    def test_a_give_of_every_status_the_column_can_hold_is_read(self):
        statuses = command_statuses()
        # The two the first migration of the command outcome is named for.
        self.assertLessEqual({"applied", "unchanged"}, statuses)
        for status in statuses:
            self.add("give", "Uzza", status, NOW - HOUR, target_arg="Zork")
        self.assertEqual({a.status for a in self.attempts()}, statuses)

    def test_the_window_is_the_time_of_asking_not_of_answering(self):
        self.add("give", "Uzza", "error", NOW - 23 * HOUR, detail="inside")
        self.add("give", "Uzza", "error", NOW - 25 * HOUR, detail="outside")
        self.add("give", "Uzza", "error", NOW - 25 * HOUR, NOW - HOUR, detail="late")
        self.assertEqual([a.detail for a in self.attempts()], ["inside"])

    def test_another_kind_is_not_read(self):
        self.add("mail", "Uzza", "error", NOW - HOUR)
        self.assertEqual(self.attempts(), [])

    def test_the_window_is_found_in_the_index(self):
        self.attempts()
        (plan,) = self.cursor.plans
        self.assertIn(
            "idx_kind_status_updated (kind=? AND status=? AND updated_at>?)", plan
        )


class TheRefusedMailRead(LogCase):
    def logout(self, name, at):
        self.db.execute("INSERT INTO characters VALUES (?, ?)", (name, at))

    def refuse(self, holder, mail_id, created, updated=None, result=REFUSED):
        self.add(
            "mail",
            holder,
            "error",
            created,
            updated,
            command=f"take-item mail:{mail_id} item:1",
            result=result,
        )

    def unloaded(self, *names):
        marks = ",".join(["%s"] * len(names))
        return bridge._unloaded_mail(self.cursor, list(names), marks)

    def test_only_a_refusal_since_the_last_logout_counts(self):
        self.logout("Uzza", NOW - 5 * HOUR)
        self.refuse("Uzza", 1, NOW - 6 * HOUR)
        self.refuse("Uzza", 2, NOW - 5 * HOUR)
        self.refuse("Uzza", 3, NOW - 4 * HOUR, NOW - 3 * HOUR)
        self.refuse("Uzza", 4, NOW - 4 * HOUR, result='{"reason":"bags are full"}')
        self.assertEqual(self.unloaded("Uzza"), {("Uzza", 2), ("Uzza", 3)})

    def test_each_holder_is_judged_by_its_own_logout(self):
        """The holder with the older logout keeps its older refusal, whichever
        order the names come in; the other's of the same age is dropped."""
        self.logout("Uzza", NOW - 9 * HOUR)
        self.logout("Zork", NOW - HOUR)
        self.refuse("Uzza", 1, NOW - 8 * HOUR)
        self.refuse("Zork", 2, NOW - 8 * HOUR)
        for names in (("Uzza", "Zork"), ("Zork", "Uzza")):
            with self.subTest(names=names):
                self.assertEqual(self.unloaded(*names), {("Uzza", 1)})

    def test_a_holder_with_no_logout_widens_the_read_to_a_letters_life(self):
        """`logout_time` is 0 until the first logout. That name is read for the
        whole 30 days, also beside one that logged out an hour ago."""
        self.logout("Uzza", 0)
        self.logout("Zork", NOW - HOUR)
        self.refuse("Uzza", 1, NOW - 29 * DAY)
        self.refuse("Uzza", 2, NOW - 31 * DAY)
        for names in (("Uzza",), ("Uzza", "Zork"), ("Zork", "Uzza")):
            with self.subTest(names=names):
                self.assertEqual(self.unloaded(*names), {("Uzza", 1)})

    def test_a_name_with_no_character_leaves_out_nothing(self):
        self.refuse("Uzza", 1, NOW - HOUR)
        self.assertEqual(self.unloaded("Uzza"), frozenset())

    def test_the_rows_are_found_in_the_index(self):
        self.logout("Uzza", NOW - 5 * HOUR)
        self.unloaded("Uzza")
        (plan,) = self.cursor.plans
        self.assertIn(
            "idx_kind_status_updated (kind=? AND status=? AND updated_at>?)", plan
        )


class TheAnsweredShareRead(LogCase):
    MEMORY_DAYS, BASE_MINUTES, CAP_HOURS = 90, 60, 168  # the bridge's defaults
    PERMANENT = "no such quest"
    TRANSIENT = "taker offline"

    def answer(self, age, reason=PERMANENT, holder="Uzza", taker="Zork", quest=1):
        """One share answered `age` seconds ago; reason None is a delivery."""
        self.add(
            "share",
            holder,
            "error" if reason else "delivered",
            NOW - age,
            target_arg=taker,
            command=f"quest:{quest}",
            result=json.dumps({"reason": reason} if reason else {"outcome": "shared"}),
        )

    def read(self, *holders):
        depth = questshare.history_depth(self.BASE_MINUTES, self.CAP_HOURS)
        with mock.patch.object(bridge, "_connect", lambda: Connection(self.cursor)):
            return bridge._answered_share_rows(
                self.MEMORY_DAYS, depth, self.CAP_HOURS, holders
            )

    def judged(self, rows):
        return questshare.backed_off(rows, self.BASE_MINUTES, self.CAP_HOURS)

    def every_answer(self, *holders):
        """What backed_off() is defined on: all answers of the memory window."""
        return [
            tuple(row)
            for row in self.db.execute(
                "SELECT target_name, target_arg, command, status, result, "
                "NOW() - updated_at FROM overseer_command WHERE kind = 'share' "
                "AND status IN ('delivered', 'error') AND updated_at > ?",
                (NOW - self.MEMORY_DAYS * DAY,),
            )
            if row["target_name"] in holders
        ]

    def test_a_share_that_was_only_delivered_is_not_read(self):
        self.answer(HOUR, reason=None)
        self.assertEqual(self.read("Uzza"), [])
        # nothing was refused, so no history is looked up at all
        self.assertEqual(len(self.cursor.plans), 1)

    def test_a_refusal_older_than_the_cap_is_not_read(self):
        """Not even beside a young delivery: the quiet time is at most the cap."""
        self.answer(self.CAP_HOURS * HOUR)
        self.answer(HOUR, reason=None)
        self.assertEqual(self.read("Uzza"), [])

    def test_a_refused_share_is_read_with_its_whole_history(self):
        self.answer(HOUR)
        self.answer(30 * DAY)
        self.answer(40 * DAY, reason=None)
        self.answer(91 * DAY)  # past the memory
        self.assertEqual(
            sorted((row[3], row[5]) for row in self.read("Uzza")),
            [("delivered", 40 * DAY), ("error", HOUR), ("error", 30 * DAY)],
        )

    def test_only_the_refused_share_of_the_asked_holder_is_read(self):
        self.answer(HOUR)
        self.answer(HOUR, reason=None, quest=2)
        self.answer(HOUR, reason=None, taker="Mokk")
        self.answer(HOUR, holder="Mokk")
        self.assertEqual(
            {row[:3] for row in self.read("Uzza")}, {("Uzza", "Zork", "quest:1")}
        )

    def test_an_unanswered_share_is_no_refusal(self):
        self.add("share", "Uzza", "pending", NOW, target_arg="Zork", command="quest:1")
        self.assertEqual(self.read("Uzza"), [])

    def test_the_refusals_are_found_in_the_index(self):
        self.answer(HOUR)
        self.read("Uzza")
        self.assertIn(
            "idx_kind_status_updated (kind=? AND status=? AND updated_at>?)",
            self.cursor.plans[0],
        )

    def test_it_holds_what_the_whole_history_holds(self):
        """Random histories, some answers near the cap and some far past it."""
        rng = random.Random(4473)
        reasons = (self.PERMANENT, self.TRANSIENT, "not on the same map", None)
        held_some = 0
        for _ in range(150):
            self.db.execute("DELETE FROM overseer_command")
            for _ in range(rng.randrange(1, 40)):
                self.answer(
                    int(rng.choice((6, 200, 2400)) * HOUR * rng.random()),
                    reason=rng.choice(reasons),
                    holder=rng.choice(("Uzza", "Mokk")),
                    quest=rng.randrange(1, 4),
                )
            expected = self.judged(self.every_answer("Uzza", "Mokk"))
            self.assertEqual(self.judged(self.read("Uzza", "Mokk")), expected)
            held_some += bool(expected)
        self.assertGreater(held_some, 50)


# The one statement _guild_train_rows ran before #4473: the oracle of the rows
# its planner has to be given, whichever way they are found.
TRAIN_ROWS_BEFORE = (
    "SELECT id, target_name, source, status, detail, result, target_arg, "
    "TIMESTAMPDIFF(MINUTE, created_at, NOW()) AS age FROM overseer_command "
    "WHERE source LIKE %s AND (created_at > NOW() - INTERVAL 1 DAY "
    "OR (status = 'error' AND ((created_at > NOW() - INTERVAL %s DAY "
    "AND (result LIKE %s OR result LIKE %s)) "
    "OR (result REGEXP %s "
    "AND id IN (SELECT MAX(id) FROM overseer_command "
    "WHERE source LIKE %s GROUP BY source)))))"
)


class TheClassTrainerRead(LogCase):
    HERE = 1  # the map every refusal and every member below is on
    NO_TRAINER = classtrain.NO_TRAINER_REASON
    NO_WAY = classtrain.NO_REACHABLE_TRAINER_REASON
    NOTHING_TO_TEACH = "no trainer here has a class spell to teach it now"

    def walk(self, name, age, reason=None, retryable=False, level=20, source=None):
        """One class walk asked `age` seconds ago; reason None is one that ran."""
        result = {"outcome": "walked"}
        if reason:
            result = {"outcome": "refused", "reason": reason, "map": self.HERE}
            result["retryable"] = retryable
        self.add(
            "cast",
            name,
            "error" if reason else "applied",
            NOW - age,
            source=source or "guildtrain:" + name,
            target_arg=str(level),
            result=json.dumps(result),
        )

    def read(self, *names):
        with mock.patch.object(bridge, "_connect", lambda: Connection(self.cursor)):
            return bridge._guild_train_rows(names)

    def before(self):
        self.cursor.execute(
            TRAIN_ROWS_BEFORE,
            (
                "guildtrain:%",
                30,
                "%" + self.NO_TRAINER + "%",
                "%" + self.NO_WAY + "%",
                '"retryable"[[:space:]]*:[[:space:]]*false',
                "guildtrain:%",
            ),
        )
        return [dict(row) for row in self.cursor.fetchall()]

    def ages(self, *names):
        return sorted((r["target_name"], r["age"] // 1440) for r in self.read(*names))

    def judged(self, rows, names, levels):
        """What the training pass makes of the rows for the members it may move."""
        walkers = {n: mock.Mock(map_id=self.HERE) for n in names}
        held = classtrain.recent_walkers(rows, levels=levels, walkers=walkers)
        knights = classtrain.recent_walkers(
            rows, knights=names, levels=levels, walkers=walkers
        )
        stranded = classtrain.stranded(rows, levels=levels)
        return (
            classtrain.summary(rows),
            classtrain.unsupported(
                classtrain.within(rows, classtrain.UNSUPPORTED_SECONDS)
            ),
            held & set(names),
            knights & set(names),
            {n: stranded[n] for n in names if n in stranded},
        )

    def test_an_empty_log_is_read_once(self):
        self.assertEqual(self.read("Uzza"), [])
        self.assertEqual(len(self.cursor.plans), 1)

    def test_everybodys_walks_of_the_day_are_read(self):
        self.walk("Uzza", HOUR)
        self.walk("Mokk", 23 * HOUR)
        self.walk("Mokk", 25 * HOUR)
        self.walk("Zork", HOUR, source="guildtrain-hearth:Zork")
        self.assertEqual(self.ages("Uzza"), [("Mokk", 0), ("Uzza", 0)])

    def test_an_older_refusal_is_read_for_the_names_alone(self):
        for name in ("Uzza", "Mokk"):
            self.walk(name, 3 * DAY, self.NO_TRAINER)
        self.assertEqual(self.ages("Uzza"), [("Uzza", 3)])
        self.assertEqual(self.ages(), [])

    def test_a_last_walk_refused_for_good_is_read_at_any_age(self):
        """And one refused for having no trainer, up to the 30 days."""
        self.walk("Uzza", 90 * DAY, self.NOTHING_TO_TEACH)
        self.walk("Mokk", 90 * DAY, "try again later", retryable=True)
        self.walk("Zork", 29 * DAY, self.NO_WAY, retryable=True)
        self.walk("Velo", 31 * DAY, self.NO_WAY, retryable=True)
        self.assertEqual(
            self.ages("Uzza", "Mokk", "Zork", "Velo"), [("Uzza", 90), ("Zork", 29)]
        )

    def test_a_no_trainer_refusal_behind_an_older_walk_is_still_read(self):
        self.walk("Uzza", 5 * DAY, self.NO_TRAINER)
        self.walk("Uzza", 3 * DAY)
        self.assertEqual(self.ages("Uzza"), [("Uzza", 5)])

    def test_a_member_walked_today_needs_no_older_row(self):
        self.walk("Uzza", 5 * DAY, self.NO_TRAINER)
        self.walk("Uzza", HOUR)
        self.assertEqual(self.ages("Uzza"), [("Uzza", 0)])
        self.assertEqual(len(self.cursor.plans), 2)

    def test_the_rows_are_found_in_the_indexes(self):
        self.walk("Uzza", 5 * DAY, self.NO_TRAINER)
        self.walk("Uzza", 3 * DAY)
        self.read("Uzza")
        _, day, last, older = self.cursor.plans
        for plan in (day, older):
            self.assertIn("idx_source_created (source=? AND created_at>?)", plan)
        self.assertIn("PRIMARY KEY (rowid=?)", last)

    def test_the_planner_judges_as_it_did_on_the_one_statement(self):
        """Random logs of three members, two of whom the pass may move."""
        rng = random.Random(4473)
        reasons = (
            None,
            self.NO_TRAINER,
            self.NO_WAY,
            self.NOTHING_TO_TEACH,
            "character is dead",
            classtrain.WATER_TRAINER_REASON,
        )
        names, levels = ("Uzza", "Mokk"), {"Uzza": 20, "Mokk": 21, "Zork": 20}
        held = stranded = 0
        for _ in range(400):
            self.db.execute("DELETE FROM overseer_command")
            # The log is written in the order of time, so its ids are too.
            ages = [
                int(rng.choice((4, 30, 1000)) * HOUR * rng.random())
                for _ in range(rng.randrange(1, 9))
            ]
            for age in sorted(ages, reverse=True):
                self.walk(
                    rng.choice(tuple(levels)),
                    age,
                    rng.choice(reasons),
                    retryable=rng.random() < 0.3,
                    level=rng.choice((20, 21)),
                )
            expected = self.judged(self.before(), names, levels)
            self.assertEqual(self.judged(self.read(*names), names, levels), expected)
            held += bool(expected[2])
            stranded += bool(expected[4])
        self.assertGreater(held, 50)
        self.assertGreater(stranded, 50)


class TheForecastsCastRead(LogCase):
    def setUp(self):
        super().setUp()
        self.db.executescript(
            "ALTER TABLE characters ADD COLUMN guid INTEGER;"
            "CREATE TABLE guild_member (guid INTEGER, guildid INTEGER);"
            "INSERT INTO characters VALUES ('Uzza', 0, 1), ('Zork', 0, 2);"
            "INSERT INTO guild_member VALUES (1, 7), (2, 8);"
        )

    def cast(self, holder, spell, created, updated=None, status="applied", kind="cast"):
        self.add(kind, holder, status, created, updated, command=str(spell))

    def casts(self):
        days = bankforecast.PACE_DAYS
        self.cursor.execute(bankforecast.CASTS_SQL, (7, days, days))
        return {tuple(row) for row in self.cursor.fetchall()}

    def test_the_applied_casts_of_the_guild_inside_seven_days_are_counted(self):
        self.cast("Uzza", 3275, NOW - HOUR)
        self.cast("Uzza", 3275, NOW - 7 * DAY + HOUR)
        self.cast("Uzza", 3276, NOW - DAY)
        self.cast("Uzza", 3275, NOW - 7 * DAY - HOUR)  # too old
        self.cast("Uzza", 3275, NOW - 7 * DAY - HOUR, NOW)  # answered late
        self.cast("Uzza", 3275, NOW - HOUR, status="error")
        self.cast("Uzza", 3275, NOW - HOUR, kind="conjure")
        self.cast("Zork", 3275, NOW - HOUR)  # another guild
        self.assertEqual(self.casts(), {("Uzza", "3275", 2), ("Uzza", "3276", 1)})

    def test_the_window_is_found_in_the_index(self):
        self.casts()
        self.assertIn(
            "idx_kind_status_updated (kind=? AND status=? AND updated_at>?)",
            self.cursor.plans[0],
        )


if __name__ == "__main__":
    unittest.main()
