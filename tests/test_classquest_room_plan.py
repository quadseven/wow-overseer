"""A full member making room for a class quest falls back to its seat bag plan.

Ticket #4431 records 11 members held on a class quest with "nothing it may
sell, mail or destroy" while the seat bag plan one rung below held stacks to
bank. The make-room ladder now falls back to the member's seat bag plan in the
plan's own order: sell, bank, destroy (only what plan_destroy names). Every
class-quest protection (_member_protected), permanent destroy refusal
(destroy_refused_guids), and retry-gate hold (bridge_hold) still stands.
"""

import json
import unittest

import classquest
import guildjobs
import keep
from test_classquest import book, class_plan
from test_classquest_room import SCALE, full, grey

BANKER = guildjobs.Spot("creature", 777, 1, 1629.0, -4373.0, name="Orgrimmar Banker")
OTHER_SIDE = "the way to the spawn crosses the other side's ground"
NO_VENDOR = "did not reach the vendor in time"


def item(guid, entry, *, price=0, item_class=12, quality=1, count=1, name="Stack"):
    return guildjobs.Carried(
        guid=guid,
        entry=entry,
        count=count,
        item_class=item_class,
        quality=quality,
        sell_price=price,
        name=name,
    )


def refused_rows(name, action, command, ages, reason, *, lasting=False):
    return guildjobs.recent_from_rows(
        [
            {
                "id": 90000 - 10 * age,
                "target_name": name,
                "source": guildjobs.source_for(action, name),
                "command": command,
                "status": "error",
                "age": age,
                "result": json.dumps(
                    {"reason": reason, "retryable": not lasting},
                    separators=(",", ":"),
                ),
            }
            for age in ages
        ]
    )


def destroy_refused(name, guid, age=25):
    return guildjobs.recent_from_rows(
        [
            {
                "id": 91000,
                "target_name": name,
                "source": guildjobs.source_for(guildjobs.SEAT_DESTROY_ACTION, name),
                "command": "destroy guid:%d count:1" % guid,
                "status": "error",
                "age": age,
                "result": json.dumps(
                    {
                        "outcome": "refused",
                        "reason": "item is a quest item",
                        "retry": "never",
                    },
                    separators=(",", ":"),
                ),
            }
        ]
    )


class ThePlanFallback(unittest.TestCase):
    def test_member_with_nothing_to_sell_banks_from_plan(self):
        # Ticket #4431 open bullet: 11 members had nothing for _room_ladder to
        # sell, mail or destroy while plan_bank held stacks to deposit.
        bankable = item(50, 9001, name="Arcane Crystal")
        m = full(carried=[bankable], plan_bank=(bankable,), banker=BANKER)
        plan = class_plan([m])
        self.assertEqual(len(plan.steps), 1)
        step = plan.steps[0]
        self.assertEqual(step.action, guildjobs.SEAT_BANK_ACTION)
        self.assertEqual(
            [(r.kind, r.command) for r in step.rows], [("bank", "deposit guid:50")]
        )
        self.assertIn("Bigzug", guildjobs.class_held(plan.lines))
        # Direct call proves class_room_step itself (not seat_loop_first below)
        # emitted the bank step.
        move = classquest.Move(kind=classquest.HUNT, quest=1498)
        direct_step, doing, note = guildjobs.class_room_step(m, move, book(), (), 5000)
        self.assertEqual(direct_step.action, guildjobs.SEAT_BANK_ACTION)
        self.assertIn("makes room in its bags", doing)
        self.assertEqual(note, "")

    def test_order_is_sell_then_bank_then_destroy(self):
        # Lead order (2026-12-30): sell, bank, destroy (only plan_destroy).
        sellable = item(51, 9002, price=50, item_class=0, name="Potion")
        bankable = item(52, 9003, name="Keeper")
        junk_destroy = item(53, 9004, name="Conjured Water")
        # Hold room-walk so _room_sale is passed over and _room_plan_step runs.
        room_held = refused_rows(
            "Bigzug",
            guildjobs.ROOM_ACTION + "-walk",
            "walk-to-vendor any",
            range(25, 150, 25),
            NO_VENDOR,
        )
        m = full(
            carried=[sellable, bankable, junk_destroy],
            plan_sales=(sellable,),
            plan_bank=(bankable,),
            plan_destroy=(junk_destroy,),
            banker=BANKER,
        )
        plan = class_plan([m], recent=room_held)
        self.assertEqual([s.action for s in plan.steps], [guildjobs.SEAT_SELL_ACTION])
        self.assertEqual([r.command for r in plan.steps[0].rows], ["guid:51"])

        # With seat-sell held by the retry gate, bank comes before destroy.
        sell_held = room_held + refused_rows(
            "Bigzug",
            guildjobs.SEAT_SELL_ACTION + "-walk",
            "walk-to-vendor any",
            range(25, 150, 25),
            NO_VENDOR,
        )
        plan = class_plan([m], recent=sell_held)
        self.assertEqual([s.action for s in plan.steps], [guildjobs.SEAT_BANK_ACTION])
        self.assertEqual([r.command for r in plan.steps[0].rows], ["deposit guid:52"])

        # With seat-bank also held by the retry gate, plan_destroy runs.
        bank_held = sell_held + refused_rows(
            "Bigzug",
            guildjobs.SEAT_BANK_ACTION + "-walk",
            BANKER.command,
            [30],
            OTHER_SIDE,
            lasting=True,
        )
        plan = class_plan([m], recent=bank_held)
        self.assertEqual(
            [s.action for s in plan.steps], [guildjobs.SEAT_DESTROY_ACTION]
        )
        self.assertEqual(
            [r.command for r in plan.steps[0].rows], ["destroy guid:53 count:1"]
        )

    def test_only_what_plan_destroy_names_is_destroyed(self):
        # An ordinary carried stack not in plan_destroy is never destroyed.
        unplanned = item(54, 9005, name="Quest Book")
        m = full(carried=[unplanned], plan_destroy=())
        move = classquest.Move(kind=classquest.HUNT, quest=1498)
        step, doing, note = guildjobs.class_room_step(m, move, book(), (), 5000)
        self.assertIsNone(step)
        self.assertEqual(doing, "")
        self.assertIn("nothing it may sell", note)


class TheGuards(unittest.TestCase):
    def test_protected_items_are_never_sold_banked_or_destroyed(self):
        # _member_protected guards class-quest items (SCALE=6486) and Soul
        # Shards (6265) across every plan rung and vendor_stacks.
        scale = item(60, SCALE, price=10, name="Singed Scale")
        shard = item(61, guildjobs.SOUL_SHARD, price=0, name="Soul Shard")
        m = full(
            carried=[scale, shard],
            plan_sales=(scale,),
            plan_bank=(scale, shard),
            plan_destroy=(scale, shard),
            banker=BANKER,
        )
        move = classquest.Move(kind=classquest.HUNT, quest=1498)
        step, doing, note = guildjobs.class_room_step(m, move, book(), (), 5000)
        self.assertIsNone(step)
        self.assertEqual(doing, "")
        self.assertIn("nothing it may sell", note)

    def test_permanently_refused_destroy_guid_is_skipped(self):
        # destroy_refused_guids skips a guid refused with retry:"never".
        bad = item(70, 9010, name="Starter")
        good = item(71, 9011, name="Conjured")
        m = full(carried=[bad, good], plan_destroy=(bad, good))
        plan = class_plan([m], recent=destroy_refused("Bigzug", 70))
        self.assertEqual(
            [s.action for s in plan.steps], [guildjobs.SEAT_DESTROY_ACTION]
        )
        self.assertEqual(
            [r.command for r in plan.steps[0].rows], ["destroy guid:71 count:1"]
        )

        # When every plan_destroy guid was refused for good, nothing runs.
        m_only_bad = full(carried=[bad], plan_destroy=(bad,))
        plan = class_plan([m_only_bad], recent=destroy_refused("Bigzug", 70))
        self.assertEqual(plan.steps, ())

    def test_reserved_plan_destroy_stack_is_kept(self):
        stack = item(72, 9012, name="Reserved")
        kept = keep.from_rows([{"character_name": "Bigzug", "item_guid": 72}])
        m = full(carried=[stack], plan_destroy=(stack,))
        plan = class_plan([m], kept=kept)
        self.assertEqual(plan.steps, ())

    def test_room_walk_held_by_retry_gate_falls_through_to_bank(self):
        # If vendor walk is retry-held, _room_sale is passed over for plan_bank.
        bankable = item(80, 9020, name="Keeper")
        held = refused_rows(
            "Bigzug",
            guildjobs.ROOM_ACTION + "-walk",
            "walk-to-vendor any",
            range(25, 150, 25),
            NO_VENDOR,
        )
        m = full(carried=[grey(1), bankable], plan_bank=(bankable,), banker=BANKER)
        plan = class_plan([m], recent=held)
        self.assertEqual([s.action for s in plan.steps], [guildjobs.SEAT_BANK_ACTION])
        self.assertEqual([r.command for r in plan.steps[0].rows], ["deposit guid:80"])

    def test_cooling_bank_step_is_not_repeated(self):
        bankable = item(81, 9021, name="Keeper")
        cooling = [
            guildjobs.Recent(
                name="Bigzug",
                action=guildjobs.SEAT_BANK_ACTION,
                age_minutes=5,
                status="applied",
            )
        ]
        m = full(carried=[bankable], plan_bank=(bankable,), banker=BANKER)
        plan = class_plan([m], recent=cooling)
        self.assertEqual(plan.steps, ())

    def test_in_combat_takes_no_plan_step(self):
        bankable = item(82, 9022, name="Keeper")
        m = full(
            carried=[bankable],
            plan_bank=(bankable,),
            banker=BANKER,
            in_combat=True,
        )
        move = classquest.Move(kind=classquest.HUNT, quest=1498)
        step, doing, note = guildjobs.class_room_step(m, move, book(), (), 5000)
        self.assertIsNone(step)
        self.assertEqual(doing, "")
        self.assertIn("nothing it may sell", note)


if __name__ == "__main__":
    unittest.main()
