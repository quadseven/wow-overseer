"""Quest 893 can be worked after a share despite earlier take refusals."""

import json
import unittest

import guildjobs
import questers
from test_questers import ORC, WARRIOR, ended, giver, quest, spawn, started
from test_questers_bridge import Pass

QID = 893
BARRENS, KALIMDOR = 17, 1
NAME = "Quester"
# Required items and drop entries from the ticket, in fixture slot order.
DROPS = {5093: (3456, 3457), 5092: (3458,), 5094: (3459,)}
NO_GIVER = "no giver of that quest in reach"


def weapons_catalogue():
    row = quest(QID, BARRENS, 24, min_level=17, title="Weapons of Choice")
    for slot, item in enumerate(DROPS, 1):
        row.update({f"item{slot}": item, f"item_count{slot}": 1})
    loot = [
        {"item": item, "entry": entry}
        for item, entries in DROPS.items()
        for entry in entries
    ]
    # Giver relation, spawn IDs, positions and dropper levels are synthetic.
    return questers.catalogue(
        [row],
        [
            giver(QID, role, 90001, 90002, 0, 0, map_id=KALIMDOR)
            for role in ("start", "end")
        ],
        [
            spawn(i, drop["entry"], i - 90000, 0, level=24, map_id=KALIMDOR)
            for i, drop in enumerate(loot, 90100)
        ],
        loot,
        [started(QID, 90002)],
        [ended(QID, 90002)],
    )


def member(log_rows=()):
    row = dict(
        guid=1,
        name=NAME,
        race=ORC,
        class_id=WARRIOR,
        level=24,
        online=1,
        map_id=KALIMDOR,
        zone_id=BARRENS,
        pos_x=0,
        pos_y=0,
    )
    return questers.members_from_rows([row], log_rows, [])[0]


def refusals():
    command = f"take quest:{QID}"
    result = json.dumps(
        dict(
            outcome="refused",
            reason=NO_GIVER,
            who=NAME,
            quest_id=QID,
            giver=0,
            holder="creature",
            status=0,
            retryable=True,
            request=command,
        ),
        separators=(",", ":"),
    )
    return questers.attempts(
        [
            dict(
                id=i,
                target_name=NAME,
                command=command,
                status="error",
                age=10 - i,
                source=guildjobs.source_for(questers.ACTION, NAME),
                result=result,
            )
            for i in range(1, questers.FAILS_BEFORE_BROKEN + 1)
        ]
    )


class WeaponsOfChoice(unittest.TestCase):
    def test_an_earlier_take_refusal_does_not_drop_the_quest_after_a_share(self):
        run = Pass([member()], cat=weapons_catalogue())
        run.tried = refusals()
        run.run(now=100)
        self.assertEqual(run.started, [])
        reason = run.broken_written[NAME][QID]
        self.assertEqual(reason, f"the quest giver would not give it: {NO_GIVER}")
        # The pass records a broken row. The next database read classifies it
        # as a transient attempt, just as bridge._fetch_quester_facts does.
        run.ledger[NAME, QID] = questers.ledger_state("broken", reason)

        # DoShare's successful AddQuest puts the quest in the recipient's log.
        # Model the saved log after the share and as each hunt adds its item.
        for progress, expected in enumerate(
            (
                "hunt-spawn creature:3456 item:5093 count:1 max:480",
                "hunt-spawn creature:3458 item:5092 count:1 max:480",
                "hunt-spawn creature:3459 item:5094 count:1 max:480",
                "turnin quest:893",
            )
        ):
            with self.subTest(progress=progress):
                log = dict(
                    guid=1,
                    quest=QID,
                    progress=progress,
                    status=questers.STATUS_COMPLETE
                    if progress == len(DROPS)
                    else questers.STATUS_INCOMPLETE,
                )
                for slot, item in enumerate(DROPS, 1):
                    log.update(
                        {f"item{slot}": item, f"itemcount{slot}": int(slot <= progress)}
                    )
                run.members = [member([log])]
                run.started.clear()
                run.run(now=220 + 120 * progress)
                self.assertEqual(
                    [row.command for step in run.started for row in step.rows],
                    [expected],
                )
                self.assertNotIn(QID, run.broken_written[NAME])
