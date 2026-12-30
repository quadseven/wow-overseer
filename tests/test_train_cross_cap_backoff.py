"""A train crossing the realm keeps refusing is not asked all day (#4253).

The short cap retry is a few minutes, spread so refused seats do not come
back together. That is right for one full boat. It is not right when the
realm stays full: the same train-cross is asked again all day, and twenty of
those refusals with nothing applied is the corps dead-loop. After a short
burst inside a day, the member waits out a long backoff and is written no
row. Fewer than that burst still uses the short retry. A class-quest
crossing's cap refusal is not this backoff.
"""

import json
import unittest

from _stub_modules import PYMYSQL, stub_modules

with stub_modules(pymysql=PYMYSQL):
    import classquest
    import classtrain
    import guildjobs
    import guildroute

SHAMAN = 7
DRAENEI = 11
KALIMDOR = 1
DARKSHORE = 148
EASTERN_KINGDOMS = 0
NAME = "Memb"
CAP = classquest.CROSS_AT_ONCE_PREFIX + " (Overseer.Cross.AtOnce)"


def _trainee():
    return classtrain.Trainee(
        name=NAME,
        guild="Cave",
        level=12,
        money=2000,
        due=classtrain.Due(count=1, copper=500),
        online=True,
        class_id=SHAMAN,
        race_id=DRAENEI,
    )


def _walker():
    return guildroute.Walker(
        name=NAME,
        map_id=KALIMDOR,
        zone_id=DARKSHORE,
        in_combat=False,
        by_row=True,
    )


def _spawns():
    return [
        {"map": KALIMDOR, "class_id": SHAMAN, "enemy_group": 2},
        {"map": EASTERN_KINGDOMS, "class_id": SHAMAN, "enemy_group": 4},
    ]


def _row(age, action=guildjobs.TRAIN_CROSS_ACTION, reason=CAP):
    return {
        "target_name": NAME,
        "source": guildjobs.source_for(action, NAME),
        "command": "cross-to-map map:0",
        "status": "error",
        "age": age,
        "result": json.dumps(
            {"outcome": "refused", "reason": reason, "retry": True},
            separators=(",", ":"),
        ),
    }


def _plan(rows):
    recent = guildjobs.recent_from_rows(rows)
    return classtrain.plan(
        [_trainee()],
        {NAME: _walker()},
        [],
        busy=frozenset(),
        stranded={NAME: KALIMDOR},
        trainer_spawns=_spawns(),
        cross_recent=recent,
    )


class TrainCrossCapBackoff(unittest.TestCase):
    def test_a_burst_of_cap_refusals_waits_without_another_row(self):
        # Newest is past the short retry (at most 9 minutes) and inside the hold.
        planned, notes = _plan([_row(10), _row(30), _row(50)])
        self.assertEqual(planned, [])
        self.assertEqual(len(notes), 1)
        self.assertIn(NAME, notes[0])
        self.assertIn(classquest.CROSS_AT_ONCE_PREFIX, notes[0])
        self.assertIn("110 more minutes", notes[0])

    def test_fewer_than_a_burst_still_asks_for_the_boat(self):
        planned, notes = _plan([_row(10), _row(30)])
        self.assertEqual(notes, [])
        self.assertEqual(len(planned), 1)
        self.assertIsInstance(planned[0], classtrain.Cross)
        self.assertEqual(
            planned[0].source,
            guildjobs.source_for(guildjobs.TRAIN_CROSS_ACTION, NAME),
        )

    def test_the_hold_ends_and_the_boat_is_asked_again(self):
        hold = classtrain.TRAIN_CAP_HOLD_MINUTES
        planned, notes = _plan([_row(hold), _row(hold + 40), _row(hold + 80)])
        self.assertEqual(notes, [])
        self.assertEqual(len(planned), 1)
        self.assertIsInstance(planned[0], classtrain.Cross)

    def test_a_class_quest_cap_refusal_does_not_hold_the_trainer_boat(self):
        rows = [
            _row(10, action=classquest.CROSS_ACTION),
            _row(30, action=classquest.CROSS_ACTION),
            _row(50, action=classquest.CROSS_ACTION),
        ]
        planned, notes = _plan(rows)
        self.assertEqual(notes, [])
        self.assertEqual(len(planned), 1)
        self.assertIsInstance(planned[0], classtrain.Cross)

    def test_a_later_success_clears_the_burst(self):
        # Past the ordinary crossing cooldown, so only the burst rule is in play.
        applied = _row(classquest.CROSS_COOLDOWN_MINUTES + 1)
        applied["status"] = "applied"
        applied["result"] = json.dumps({"outcome": "applied"})
        planned, notes = _plan([applied, _row(50), _row(70), _row(90)])
        self.assertEqual(notes, [])
        self.assertEqual(len(planned), 1)
        self.assertIsInstance(planned[0], classtrain.Cross)


if __name__ == "__main__":
    unittest.main()
