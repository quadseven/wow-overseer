"""A raid seat short of room destroys the grey quest starters the families'
heads already let go (#3731), and only while the module takes `allow:starter`.

`seatbags.plan_for` picks them, `guildjobs.plan` writes the row, and the
bridge's read says whether the module knows the word.
"""

from __future__ import annotations

import types
import unittest
from dataclasses import replace
from unittest import mock

import itemplan
import itemplan_shadow
import seatbags
from _stub_modules import PYMYSQL, fresh_import
from test_guild_seat_bags import SEAT, extras_for, row, seat
from test_guildjobs import only_step, plan


def starter(guid, **over):
    facts = dict(item_class=12, sell=0, quest_item=True, grey_starter=1)
    return row(guid, 8000 + guid, "Rider's Leaflet", **{**facts, **over})


def plan_of(rows, *, may=True, free=2, name=SEAT, keep=()):
    rows = [dict(r, holder=name) for r in rows]
    extras = replace(extras_for(rows), destroy_starter=may)
    return seatbags.plan_for(
        [name], "Cave", rows, {name: free}, extras, keep_names=keep
    )


def destroyed(*args, **kw):
    got = plan_of(*args, **kw).destroys
    return {c.guid: c.destroy_flags for held in got.values() for c in held}


class WhatTheSeatLetsGo(unittest.TestCase):
    def test_a_grey_starter_goes_with_the_modules_word(self):
        got = plan_of([starter(1)])
        self.assertEqual(
            [(c.guid, c.destroy_flags) for c in got.destroys[SEAT]],
            [(1, "allow:starter")],
        )
        self.assertFalse(got.banks.get(SEAT))

    def test_a_bound_piece_of_gear_says_so_too(self):
        got = destroyed([starter(1, item_class=4, quality=2, quest_item=False)])
        self.assertEqual(got, {1: "allow:bound allow:starter"})

    def test_without_the_modules_word_nothing_changes(self):
        got = plan_of([starter(1)], may=False)
        self.assertFalse(got.destroys.get(SEAT))
        self.assertEqual([c.guid for c in got.banks[SEAT]], [1])

    def test_every_other_starter_stays(self):
        for kept in (
            starter(1, grey_starter=0),
            starter(1, sell=5),
            starter(1, quality=3),
            starter(1, reagent=True),
        ):
            self.assertEqual(destroyed([kept]), {}, kept)
        self.assertEqual(destroyed([starter(1)], keep=("Rider's Leaflet",)), {})

    def test_a_seat_with_room_and_a_member_without_a_seat_keep_theirs(self):
        self.assertEqual(destroyed([starter(1)], free=itemplan.BAG_FLOOR), {})
        self.assertEqual(destroyed([starter(1)], name="Mudfoot"), {})


class TheRowTheWorldReads(unittest.TestCase):
    def step(self, *rows):
        member = seatbags.attach([seat(free_slots=2)], plan_of(rows), (), 100.0)[0]
        return only_step(plan([member]), SEAT)

    def test_the_flag_stands_behind_the_stack(self):
        step = self.step(starter(1))
        self.assertEqual(
            [r.command for r in step.rows], ["destroy guid:1 count:1 allow:starter"]
        )
        self.assertIn("starts a quest far below its level", step.said)

    def test_a_plain_leftover_keeps_the_old_row(self):
        leftover = row(2, 8002, "Torn Page", item_class=12, sell=0, quest_needed=False)
        self.assertEqual(
            [r.command for r in self.step(leftover).rows], ["destroy guid:2 count:1"]
        )


class TheBridgeAsksTheModule(unittest.TestCase):
    def test_the_seats_read_carries_the_modules_word(self):
        discord = types.ModuleType("discord")
        discord.Client = object
        bridge = fresh_import("bridge", discord=discord, pymysql=PYMYSQL)
        reads = ("_fetch_vendor_items", "_fetch_free_slots", "_fetch_surplus_gear")
        for word in (True, False):
            with contexts(
                *(mock.patch.object(bridge, r, return_value=[]) for r in reads),
                mock.patch.object(bridge, "_fetch_family_equipped", return_value=[]),
                mock.patch.object(
                    bridge, "_itemplan_reads", return_value=itemplan_shadow.Extras()
                ),
                mock.patch.object(
                    bridge, "_cached_module_destroy_starter", return_value=word
                ),
            ):
                self.assertIs(bridge._read_seat_bags([SEAT])[3].destroy_starter, word)


class contexts:
    """Several patches as one."""

    def __init__(self, *patches):
        self.patches = patches

    def __enter__(self):
        for p in self.patches:
            p.start()

    def __exit__(self, *_exc):
        for p in self.patches:
            p.stop()


if __name__ == "__main__":
    unittest.main()
