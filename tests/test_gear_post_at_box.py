"""A holder that reaches a mailbox on any errand posts its waiting gear there
(#3731).

The routing pass writes a letter only when it runs in the minute the holder
stands at a box. A guild bot walks to a mailbox for its post, for a craft or for
supplies far more often than that, and its waiting pieces left the box with it.
These tests run the bridge's own walk follow, which every such errand uses.
"""

import asyncio
import types
import unittest
from unittest import mock

from _stub_modules import PYMYSQL, fresh_import, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import gearroutingexec as gx
    import guildroute


def _import_bridge():
    stub = types.ModuleType("discord")

    class Client:
        def __init__(self, *args, **kwargs):
            pass

    stub.Client = Client
    return fresh_import("bridge", discord=stub, pymysql=PYMYSQL)


bridge = _import_bridge()

ARRIVED = {
    "status": "applied",
    "detail": "",
    "result": {"outcome": "arrived", "reached": {"name": "Mailbox", "yards": 2.0}},
}
REFUSED = {
    "status": "error",
    "detail": "character is on a flight path",
    "result": {},
}


def waiting(holder="Ugg", taker="Mokk", guid=501, item="Fez", gain=40):
    return gx.Waiting(holder, taker, item, guid, gain)


class WhichLettersABoxTakes(unittest.TestCase):
    def letters(self, routes, carried, seen=(), limit=10, room=None):
        return gx.letters_at_box(routes, "Ugg", carried, seen, limit, room)

    def test_a_letter_waits_for_a_free_place_of_its_receiver(self):
        routes = [waiting(guid=1), waiting(guid=2, taker="Drog")]
        got = self.letters(
            routes, {("Ugg", 1), ("Ugg", 2)}, room={"Mokk": 0, "Drog": 3}
        )
        self.assertEqual(["Drog"], [x.taker for x in got])

    def test_a_visit_posts_no_more_to_one_receiver_than_it_can_open(self):
        routes = [waiting(guid=n) for n in (1, 2, 3)]
        got = self.letters(routes, {("Ugg", n) for n in (1, 2, 3)}, room={"Mokk": 2})
        self.assertEqual([1, 2], [x.guid for x in got])

    def test_a_receiver_whose_bags_were_not_read_is_posted_to(self):
        self.assertEqual(1, len(self.letters([waiting()], {("Ugg", 501)}, room={})))

    def test_only_the_holder_at_the_box_posts(self):
        got = self.letters(
            [waiting(), waiting(holder="Drog", guid=502)],
            {("Ugg", 501), ("Drog", 502)},
        )
        self.assertEqual(
            [("Ugg", "Mokk", 501)], [(r.holder, r.taker, r.guid) for r in got]
        )
        self.assertEqual("mail", got[0].verb)
        self.assertEqual("send item:501 subject:Fez", got[0].command)

    def test_a_piece_that_left_the_bags_is_not_posted(self):
        self.assertEqual([], self.letters([waiting()], set()))

    def test_a_letter_written_a_moment_ago_is_not_written_twice(self):
        seen = {("Ugg", "send item:501 subject:Fez")}
        self.assertEqual([], self.letters([waiting()], {("Ugg", 501)}, seen))

    def test_a_trade_already_asked_for_is_not_doubled_by_a_letter(self):
        self.assertEqual(
            [], self.letters([waiting()], {("Ugg", 501)}, {("Ugg", "guid:501")})
        )

    def test_a_visit_has_its_limit_and_the_best_gain_goes_first(self):
        routes = [waiting(guid=n, taker="T%d" % n) for n in (1, 2, 3)]
        got = self.letters(routes, {("Ugg", n) for n in (1, 2, 3)}, limit=2)
        self.assertEqual([1, 2], [r.guid for r in got])


class TheWalkThatArrivesPosts(unittest.TestCase):
    def walk(self, row, *, routes=None, age=0.0, goal="a mailbox", runs=(), **patches):
        written = []

        def insert(route):
            written.append((route.verb, route.holder, route.taker, route.command))
            return 1

        async def no_sleep(_seconds):
            return None

        me = bridge.Bridge.__new__(bridge.Bridge)
        me._guild_mail_runs = {name: 0.0 for name in runs}
        me._gear_waiting = (
            bridge.time.monotonic() - age,
            tuple([waiting()] if routes is None else routes),
        )
        room = patches.pop("room", {"Mokk": 4})
        gear = patches.pop("gear", lambda names: [{"holder": "Ugg", "item_guid": 501}])
        with (
            mock.patch.object(bridge, "_command_answer", lambda _row: row),
            mock.patch.object(bridge, "_recent_route_keys", lambda _minutes: set()),
            mock.patch.object(bridge, "_fetch_scored_gear", gear),
            mock.patch.object(bridge, "_insert_route", insert),
            mock.patch.object(bridge, "_fetch_free_slots", lambda _names: room),
            mock.patch.object(bridge.asyncio, "sleep", no_sleep),
        ):
            answer = asyncio.run(me._await_mail_walk("Ugg", 7, 600.0, goal))
        return answer, written

    def test_an_errand_that_reaches_a_mailbox_posts_the_waiting_piece(self):
        answer, written = self.walk(ARRIVED)
        self.assertEqual(guildroute.ARRIVED, answer.state)
        self.assertEqual(
            [("mail", "Ugg", "Mokk", "send item:501 subject:Fez")], written
        )

    def test_a_full_receivers_piece_stays_with_the_holder_at_the_box(self):
        self.assertEqual([], self.walk(ARRIVED, room={"Mokk": 0})[1])

    def test_a_walk_that_did_not_arrive_posts_nothing(self):
        self.assertEqual([], self.walk(REFUSED)[1])

    def test_a_walk_to_a_vendor_posts_nothing(self):
        self.assertEqual([], self.walk(ARRIVED, goal="a vendor")[1])

    def test_routes_the_pass_judged_too_long_ago_are_not_posted(self):
        age = bridge.GEAR_POST_SECONDS + 1
        self.assertEqual([], self.walk(ARRIVED, age=age)[1])

    def test_the_mail_runs_own_walk_leaves_its_letter_to_its_follower(self):
        self.assertEqual([], self.walk(ARRIVED, runs=["Ugg"])[1])

    def test_the_mail_run_posts_its_own_letter_and_then_the_holders_others(self):
        posted, order = [], []
        me = types.SimpleNamespace(_guild_mail_runs={"Ugg": 0.0})

        async def rest(holder):
            order.append((holder, len(posted)))

        me._post_waiting_gear = rest
        run = guildroute.MailRun("Ugg", "Mokk", "Fez", 501, 40, "", "", 10.0)
        answer = guildroute.WalkAnswer(guildroute.ARRIVED, "Ugg stands at Mailbox")
        with (
            mock.patch.object(bridge, "_recent_route_keys", lambda _minutes: set()),
            mock.patch.object(bridge, "_insert_route", lambda r: posted.append(r) or 1),
        ):
            asyncio.run(bridge.Bridge._end_mail_walk(me, run, 7, answer))
        self.assertEqual([run], posted)
        self.assertEqual([("Ugg", 1)], order)

    def test_a_failed_read_does_not_cost_the_errand_its_arrival(self):
        def broken(_names):
            raise bridge.pymysql.err.MySQLError(2013, "lost")

        with self.assertLogs(bridge.log, "ERROR"):
            answer, written = self.walk(ARRIVED, gear=broken)
        self.assertEqual(guildroute.ARRIVED, answer.state)
        self.assertEqual([], written)

    def test_nothing_is_read_for_a_holder_with_no_waiting_piece(self):
        def unasked(_names):
            raise AssertionError("read for nobody")

        self.assertEqual([], self.walk(ARRIVED, routes=[], gear=unasked)[1])


if __name__ == "__main__":
    unittest.main()
