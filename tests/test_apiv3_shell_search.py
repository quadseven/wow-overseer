"""GET /api/v3/shell and /api/v3/search, and the v3 performance budget.

The shell composes the eye, the family and guild lists and the shared roster
build; search reuses the v2 search source in process. These tests stand at
the routes and at the composition seam: synthetic source payloads in, the
envelope a page would draw out. The budget tests measure source calls and
plain and gzipped bytes for Now, shell and a full search answer, and pin the
send path the map server actually has: no-cache with a byte ETag, a bodyless
304, and gzip only at or over its threshold.
"""

import contextlib
import gzip
import json
import logging
import unittest
from unittest import mock

import test_apiv3_now as fx

NOW = fx.NOW


def setUpModule():
    logging.getLogger("apiv3.shell").disabled = True
    logging.getLogger("apiv3.search").disabled = True


def tearDownModule():
    logging.getLogger("apiv3.shell").disabled = False
    logging.getLogger("apiv3.search").disabled = False


def shell_api():
    from apiv3 import shell

    return shell


def search_api():
    from apiv3 import search

    return search


def roster_with_problems():
    members = fx.roster_payload()["members"]
    members[1].update(stuck=True, blocker="Waiting for bag room.", since=NOW - 7200)
    members[6].update(stuck=True, blocker="Waiting for a vendor.", since=NOW - 3600)
    return fx.roster_payload(
        members,
        stalls=[
            {
                "leader": "Beta",
                "members": fx.FAMILIES["Beta"],
                "since": NOW - 3600,
                "blocker": "Waiting for a vendor.",
            }
        ],
    )


@contextlib.contextmanager
def roster_source(roster=None):
    def read(_query, _ctx):
        if isinstance(roster, BaseException):
            raise roster
        return 200, roster if roster is not None else roster_with_problems()

    with mock.patch.object(shell_api().members, "roster", read):
        yield


def build_shell(ctx=None, at=NOW, roster=None):
    with roster_source(roster):
        return shell_api().build_shell(ctx or fx.context(), at)


def search_payload(q, rows=6):
    return {
        "q": q,
        "members": [
            {
                "name": "Member%s" % "abcdef"[i],
                "level": 52 + i,
                "class": "Mage",
                "guild": "Alphaguild",
                "online": i % 2 == 0,
            }
            for i in range(rows)
        ],
        "items": [
            {
                "entry": 1000 + i,
                "name": "A reasonably long item name, number %d" % i,
                "quality": 3,
                "item_level": 55 + i,
                "icon": "inv_test_%d" % i,
            }
            for i in range(rows)
        ],
        "quests": [
            {
                "quest": 2000 + i,
                "title": "A reasonably long quest title, part %d" % i,
                "level": 50 + i,
                "holders": ["Alpha", "Alphab"],
            }
            for i in range(rows)
        ],
        "dungeons": [
            {"map": 36 + i, "name": "Dungeon Number %d" % i, "guild": "Alphaguild"}
            for i in range(rows)
        ],
        "runs": [
            {
                "id": 3000 + i,
                "guild": "Alphaguild",
                "place": "Dungeon Number %d" % i,
                "state": "ended",
                "run_state": "cleared",
                "outcome": "cleared",
                "bosses_done": 5,
                "bosses_total": 7,
                "when": "2023-11-14 20:00:00",
            }
            for i in range(rows)
        ],
    }


@contextlib.contextmanager
def search_source(answer=None, calls=None):
    def read(query, _ctx):
        if calls is not None:
            calls.append(query["q"][0])
        if isinstance(answer, BaseException):
            raise answer
        if isinstance(answer, int):
            return answer, {"error": "synthetic"}
        return 200, answer if answer is not None else search_payload(query["q"][0])

    with mock.patch.object(search_api().search_read, "search", read):
        yield


class TheShell(unittest.TestCase):
    def test_the_routes_are_served(self):
        self.assertIn("/api/v3/shell", fx.apiv3.ROUTES)
        self.assertIn("/api/v3/search", fx.apiv3.ROUTES)

    def test_one_envelope_carries_verdict_lists_counts_and_clocks(self):
        got = build_shell()
        self.assertEqual(
            set(got),
            {"generated_at", "version", "partial", "sources", "unknowns", "data"},
        )
        self.assertEqual(got["generated_at"], NOW)
        self.assertFalse(got["partial"])
        self.assertEqual(got["unknowns"], [])
        self.assertEqual(
            {k: v["state"] for k, v in got["sources"].items()},
            {"eye": "ok", "families": "ok", "roster": "ok"},
        )
        # The roster is a shared build of its own: its clock, not this one.
        self.assertEqual(got["sources"]["roster"]["checked_at"], NOW)
        data = got["data"]
        self.assertEqual(data["realm"]["verdict"]["tone"], "ok")
        self.assertEqual(
            data["families"],
            [{"key": k, "names": v} for k, v in fx.FAMILIES.items()],
        )
        self.assertEqual(data["guilds"], fx.GUILDS)
        self.assertEqual(data["attention"], {"stuck_members": 2, "stalled_families": 1})
        self.assertEqual(
            data["search"], {"min_chars": 2, "max_chars": 40, "max_per_group": 6}
        )
        # Nothing broad rides in the shell.
        wire = json.dumps(got)
        for absent in ("chronicle", "loot", "readiness", 'members": [{', "tiers"):
            self.assertNotIn(absent, wire)

    def test_the_verdict_agrees_with_now_on_the_same_eye(self):
        eye = fx.eye_payload(("ON", "ON", "PARTIAL", "ON", "OFF"))
        ctx = fx.context(eye=lambda: eye)
        shell = build_shell(ctx)
        with fx.sources(roster=roster_with_problems()):
            now = fx.now_api.build_now(ctx, NOW)
        self.assertEqual(
            shell["data"]["realm"]["verdict"], now["data"]["realm"]["verdict"]
        )
        self.assertEqual(shell["data"]["realm"]["verdict"]["tone"], "bad")

    def test_a_measured_quiet_roster_counts_zero_and_a_failed_one_null(self):
        quiet = build_shell(roster=fx.roster_payload())
        self.assertEqual(
            quiet["data"]["attention"], {"stuck_members": 0, "stalled_families": 0}
        )
        got = build_shell(roster=OSError("synthetic roster failure"))
        self.assertTrue(got["partial"])
        self.assertIsNone(got["data"]["attention"])
        self.assertIn("attention", got["unknowns"])
        self.assertEqual(got["sources"]["roster"]["state"], "failed")
        self.assertIsNotNone(got["data"]["realm"])
        self.assertNotIn("synthetic", json.dumps(got))

    def test_a_failed_eye_or_family_list_nulls_only_its_section(self):
        def eye():
            raise OSError("synthetic eye failure")

        got = build_shell(fx.context(eye=eye))
        self.assertIsNone(got["data"]["realm"])
        self.assertIn("realm", got["unknowns"])
        self.assertEqual(got["data"]["attention"]["stuck_members"], 2)
        got = build_shell(fx.context(families=fx.FakeFamilies(fail=True)))
        self.assertIsNone(got["data"]["families"])
        self.assertIsNone(got["data"]["guilds"])
        self.assertTrue({"families", "guilds"} <= set(got["unknowns"]))
        self.assertIsNotNone(got["data"]["realm"])

    def test_every_source_down_raises_for_the_shared_503(self):
        def eye():
            raise OSError("synthetic eye failure")

        ctx = fx.context(eye=eye, families=fx.FakeFamilies(fail=True))
        with self.assertRaises(OSError):
            build_shell(ctx, roster=OSError("synthetic roster failure"))

    def test_no_query_parameters_are_accepted(self):
        code, payload = shell_api().shell({"guild": ["x"]}, fx.context())
        self.assertEqual(code, 400)
        self.assertIn("error", payload)


class TheSearch(unittest.TestCase):
    def ask(self, query, answer=None, calls=None):
        with search_source(answer, calls):
            return search_api().search(query, fx.context())

    def test_one_envelope_carries_the_bounded_groups(self):
        code, got = self.ask({"q": ["  Alpha   One "], "limit": ["3"]})
        self.assertEqual(code, 200)
        self.assertFalse(got["partial"])
        self.assertEqual(got["sources"]["search"]["state"], "ok")
        data = got["data"]
        self.assertEqual((data["q"], data["limit"]), ("alpha one", 3))
        for group in ("members", "items", "quests", "dungeons", "runs"):
            self.assertEqual(len(data[group]), 3, group)

    def test_the_default_limit_is_the_source_cap(self):
        _code, got = self.ask({"q": ["defaultcap"]})
        self.assertEqual(got["data"]["limit"], 6)
        self.assertEqual(len(got["data"]["members"]), 6)

    def test_bad_parameters_are_a_400_and_ask_nothing(self):
        calls = []
        bad = (
            {},
            {"q": ["ab"], "guild": ["x"]},
            {"q": ["ab", "cd"]},
            {"q": ["ab"], "limit": ["2", "3"]},
            {"q": ["x" * 41]},
            {"q": ["a\x00b"]},
            {"q": ["ab"], "limit": ["0"]},
            {"q": ["ab"], "limit": ["7"]},
            {"q": ["ab"], "limit": ["two"]},
            {"q": ["ab"], "limit": [" 2"]},
            {"q": ["ab"], "limit": ["+2"]},
            {"q": ["ab"], "limit": ["9" * 5000]},
        )
        for query in bad:
            with self.subTest(query=query):
                code, payload = self.ask(query, calls=calls)
                self.assertEqual(code, 400)
                self.assertIn("error", payload)
        self.assertEqual(calls, [])

    def test_a_short_query_is_none_not_a_search(self):
        calls = []
        code, got = self.ask({"q": ["a"]}, calls=calls)
        self.assertEqual(code, 200)
        self.assertEqual(got["sources"]["search"]["state"], "none")
        self.assertEqual(got["data"]["members"], [])
        self.assertEqual(calls, [])

    def test_a_failed_source_is_null_groups_never_no_results(self):
        for answer in (OSError("synthetic search failure"), 503):
            with self.subTest(answer=type(answer).__name__):
                code, got = self.ask(
                    {"q": ["fail%s" % type(answer).__name__.lower()]}, answer=answer
                )
                self.assertEqual(code, 200)
                self.assertTrue(got["partial"])
                self.assertEqual(got["sources"]["search"]["state"], "failed")
                for group in ("members", "items", "quests", "dungeons", "runs"):
                    self.assertIsNone(got["data"][group])
                    self.assertIn(group, got["unknowns"])
                self.assertNotIn("synthetic", json.dumps(got))

    def test_a_failure_is_not_cached(self):
        calls = []
        self.ask({"q": ["retryme"]}, answer=OSError("down"), calls=calls)
        code, got = self.ask({"q": ["retryme"]}, calls=calls)
        self.assertEqual((code, got["partial"]), (200, False))
        self.assertEqual(calls, ["retryme", "retryme"])


class TheBudget(unittest.TestCase):
    def test_shell_callers_inside_the_window_share_one_build(self):
        calls = []

        def eye():
            calls.append("eye")
            return fx.eye_payload()

        reader = fx.FakeReader()
        shared = fx.readcache.ReadCache(
            5.0, open_reader=lambda: contextlib.nullcontext(reader)
        )
        ctx = fx.context(reader, eye=eye, shared=shared)
        with roster_source():
            one = shell_api().shell({}, ctx)
            two = shell_api().shell({}, ctx)
        self.assertEqual(calls, ["eye"])
        self.assertEqual(json.dumps(one[1]).encode(), json.dumps(two[1]).encode())

    def test_a_cached_search_asks_the_source_once_and_keeps_its_bytes(self):
        calls = []
        with search_source(calls=calls):
            one = search_api().search(
                {"q": ["cachedword"], "limit": ["4"]}, fx.context()
            )
            two = search_api().search(
                {"q": ["CachedWord"], "limit": ["4"]}, fx.context()
            )
        self.assertEqual(calls, ["cachedword"])
        self.assertEqual(json.dumps(one[1]).encode(), json.dumps(two[1]).encode())

    def test_now_shell_and_search_fit_their_budgets(self):
        # A realistic Now: two large guilds behind their families, runs out
        # and back, problems enough to fill attention. Words differ row by
        # row so gzip is not one line repeated.
        members = []
        for guild, prefix in (("Alphaguild", "Alpha"), ("Betaguild", "Beta")):
            for i in range(86):
                members.append(
                    fx.member(
                        fx._name(prefix, i),
                        guild=guild,
                        level=60 if i % 3 else 52 + i % 8,
                        stuck=i % 7 == 0,
                        blocker="Waiting at step %d of %d." % (i % 5 + 1, i % 9 + 5)
                        if i % 7 == 0
                        else "",
                        since=NOW - 3600 * (i % 9 + 1) - i * 37 if i % 7 == 0 else None,
                        line="Questing on errand %d." % i,
                    )
                )
        for key, names in fx.FAMILIES.items():
            members += [
                fx.member(n, guild=key + "guild", family=key, line="Leg %d." % i)
                for i, n in enumerate(names)
            ]
        roster = fx.roster_payload(members)
        reader = fx.FakeReader(
            active=[fx.run_row(i + 1, deaths=i) for i in range(8)],
            recent=[fx.run_row(i + 20, state="ended", deaths=i) for i in range(12)],
        )
        eye_calls = []

        def eye():
            eye_calls.append(1)
            return fx.eye_payload()

        with fx.sources(roster=roster):
            now = fx.now_api.build_now(fx.context(reader, eye=eye), NOW)
        shell = build_shell(roster=roster)
        with search_source():
            _code, search = search_api().search({"q": ["budgetword"]}, fx.context())
        budgets = {
            # name: (answer, plain bytes at most, gzipped bytes at most)
            "now": (now, 48_000, 12_000),
            "shell": (shell, 3_000, 1_200),
            "search": (search, 8_000, 2_000),
        }
        self.assertEqual(len(eye_calls), 1)
        for name, (answer, plain_cap, gzip_cap) in budgets.items():
            body = json.dumps(answer).encode()
            packed = gzip.compress(body, 5, mtime=0)
            print(
                "v3 %s budget fixture: %d json bytes, %d gzip bytes"
                % (name, len(body), len(packed))
            )
            self.assertLess(len(body), plain_cap, name)
            self.assertLess(len(packed), gzip_cap, name)

    def test_the_send_path_revalidates_and_gzips_only_over_its_threshold(self):
        # As map_server._send implements it: a successful GET is no-cache
        # with a strong ETag of its bytes; If-None-Match answers a bodyless
        # 304; JSON gzips only at or over GZIP_MIN_BYTES, under a -gz tag.
        small = json.dumps(build_shell()).encode()
        self.assertLess(len(small), fx.map_server.GZIP_MIN_BYTES)
        handler = fx.FakeHandler("/api/v3/shell", {"Accept-Encoding": "gzip"})
        handler._send(200, "application/json", small)
        self.assertEqual(handler.sent_headers["Cache-Control"], "no-cache")
        self.assertNotIn("Content-Encoding", handler.sent_headers)
        again = fx.FakeHandler(
            "/api/v3/shell", {"If-None-Match": handler.sent_headers["ETag"]}
        )
        again._send(200, "application/json", small)
        self.assertEqual((again.codes, again.chunks), ([304], []))

        large = json.dumps({"rows": ["row %d" % i for i in range(600)]}).encode()
        self.assertGreaterEqual(len(large), fx.map_server.GZIP_MIN_BYTES)
        packed = fx.FakeHandler("/api/v3/now", {"Accept-Encoding": "gzip"})
        packed._send(200, "application/json", large)
        self.assertEqual(packed.sent_headers["Content-Encoding"], "gzip")
        self.assertTrue(packed.sent_headers["ETag"].endswith('-gz"'))
        self.assertEqual(gzip.decompress(b"".join(packed.chunks)), large)
        refused = fx.FakeHandler("/api/v3/now", {"Accept-Encoding": "gzip;q=0"})
        refused._send(200, "application/json", large)
        self.assertNotIn("Content-Encoding", refused.sent_headers)
        self.assertNotEqual(refused.sent_headers["ETag"], packed.sent_headers["ETag"])


if __name__ == "__main__":
    unittest.main()
