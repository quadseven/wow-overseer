"""Derive a scenario's expected claims from its capture (#2281).

THIS MODULE IMPORTS NOTHING FROM THE OVERSEER, and a test pins that. The
expected outputs of a fixture must come from the realm's credited record at
capture time, never from the code under test; a module that called the
overseer's own functions to say what the realm credited would make every
fixture agree with the code by construction.

THE RULE, from the not-a-full-clear incident: trust credited encounter
records, never a run's own complete flag. A run is a clear only when it went
in, ended `cleared`, and its credited tally holds every encounter it expects.
The word `cleared` is necessary and never sufficient: the finder ends a
dungeon on its last boss with others still standing.

The credited record in a Chronicle capture is the run table's tally
(`bosses_done` of `bosses_total`). A run with no tally says nothing about
what was credited, so nothing is derived for it.

The goal surface is the one place that rule does not decide the claim:
`cleared` there counts runs that ended `cleared`, which is what the goal
page reports, and is not a credited full clear.
"""

from __future__ import annotations

CLEARED = "cleared"
RUN = "run"
GOAL = "goal"
WENT_IN = (CLEARED, "wiped", "abandoned", "timed out", "stalled")
WON_BY_COUNCIL = "won by loot council"
ITEM_KINDS = ("item_loot", "item_equip")


def _item_order(claim: dict) -> tuple:
    return (claim["member"], claim["entry"], claim["source"])


class NoCreditedRecord(ValueError):
    """The capture holds no credited tally for a run it shows."""


def _is_run_row(row) -> bool:
    return (
        isinstance(row, dict)
        and "id" in row
        and "outcome" in row
        and "bosses_done" in row
        and "bosses_total" in row
    )


def claims(fx) -> dict:
    """The claims the capture's credited record supports, for the fixture's
    surface: per run for a chronicle, per gear item for a run, the run
    tallies for a goal window."""
    if fx.surface == GOAL:
        return _goal_claims(fx)
    if fx.surface == RUN:
        return _run_claims(fx)
    return _chronicle_claims(fx)


def _gear_claims(fx) -> list:
    """One claim per gear row the capture holds: its wearer, its item and how
    it was got. The rows of the overseer_event read are loot or equip by the
    row's own `kind`; every row of the council read is a won item."""
    items = []
    for read in fx.reads:
        if "overseer_event" in read.sql and "item_loot" in read.sql:
            for row in read.rows:
                if row.get("kind") not in ITEM_KINDS:
                    continue
                source = "equipped" if row["kind"] == "item_equip" else "looted"
                items.append((row, source))
        elif "overseer_loot_council" in read.sql:
            items.extend((row, WON_BY_COUNCIL) for row in read.rows)
    return [
        {
            "member": row["member"],
            "entry": int(row.get("entry") or 0),
            "source": source,
        }
        for row, source in items
    ]


def _run_claims(fx) -> dict:
    """The gear the capture's own rows say each seated member got, per item."""
    items = _gear_claims(fx)
    if not items:
        raise NoCreditedRecord(
            "run %s: the capture holds no gear rows" % fx.args.get("run")
        )
    return {"items": sorted(items, key=_item_order)}


def _chronicle_claims(fx) -> dict:
    """The claims the capture's credited record supports, per run."""
    seen: dict = {}
    for read in fx.reads:
        for row in read.rows:
            if not _is_run_row(row):
                continue
            run = int(row["id"])
            done = int(row.get("bosses_done") or 0)
            total = int(row.get("bosses_total") or 0)
            if total <= 0:
                continue
            seen[run] = {
                "run": run,
                "credited": done,
                "of": total,
                "clear": row["outcome"] == CLEARED and done >= total,
            }
    if not seen:
        runs = [
            int(row["id"]) for read in fx.reads for row in read.rows if _is_run_row(row)
        ]
        detail = ", ".join("run %d" % run for run in runs[:5])
        raise NoCreditedRecord(
            (detail + ": " if detail else "") + "the capture holds no credited tally"
        )
    return {"runs": [seen[run] for run in sorted(seen)]}


def _goal_claims(fx) -> dict:
    """The goal page's run tallies counted from the captured run rows alone.

    A capture with no run read says nothing about the window and is refused;
    a run read with no rows is a real empty window and tallies zero.
    """
    reads = [read for read in fx.reads if "overseer_guild_run" in read.sql]
    if not reads:
        raise NoCreditedRecord("the capture holds no run read")
    rows = [row for read in reads for row in read.rows if isinstance(row, dict)]

    def count(outcome: str) -> int:
        return sum(1 for row in rows if row.get("outcome") == outcome)

    entered = sum(1 for row in rows if row.get("outcome") in WENT_IN)
    cleared = count(CLEARED)
    return {
        "runs": {
            "formed": len(rows),
            "refused": count("refused"),
            "not_entered": count("not entered"),
            "in_flight": sum(1 for row in rows if row.get("state") != "ended"),
            "entered": entered,
            "cleared": cleared,
            "wiped": count("wiped"),
            "abandoned": count("abandoned"),
            "timed_out": count("timed out"),
            "clears_per_attempt": round(cleared / entered, 2) if entered else None,
        }
    }
