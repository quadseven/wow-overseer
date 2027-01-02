"""A decree that requires a log line is pinned to the code that writes the line.

Since #2767 a log check can require a line (`at_least`) or cap one (`at_most`).
A pattern that no code emits makes such a check useless in the worst way: a
required line that is never written fails every run, and a capped line that is
never written passes every run. So every bounded log check, and every log precondition (a scenario witness), in a
shipped decree is listed here beside the format string of each call that writes its line, and:

- the format string must still be in the pinned source, at that level and on
  that logger, so a reworded line turns this file red before it turns a
  proving run red;
- the line must reach a log the judge reads, at a level that keeps it: the
  file appender that `submit.BASELINE` adds for a module or playerbots line,
  and the bridge sidecar's log (read on a bridge-on decree only, see
  `judge.log_reader`) for a bridge line;
- the pattern must match the line as the source formats it, and must not match
  the sibling line the same code writes when the thing did not happen.

The pinned sources are the mod-overseer submodule at its pinned commit, the
immutable raid fix in its history, the test copies of the playerbots patches
under patches/, and the bridge
(bridge.py and the modules it formats with). A bounded check whose line is
written by none of them (a core line, a dungeon module line, or a module line
from a commit newer than the pin) is listed in UNPINNABLE with that reason, so
a new check is either pinned or named there, never silently neither.
Decrees whose header still says a criterion was narrowed are listed in
STILL_NARROWED.
"""

import pathlib
import re
import tempfile
import unittest
from typing import NamedTuple

import flightlearn
import modsource
import raidprep
import raidrun
import townerrand
from ephemeral import judge, lint, podpaths, submit
from ephemeral.miniyaml import loads

ROOT = pathlib.Path(__file__).resolve().parent.parent
DECREE_DIR = ROOT / "data" / "decrees"
BRIDGE = ROOT / "bridge.py"
REFLECT_PATCH = (
    ROOT
    / "patches"
    / "mod-playerbots"
    / "0017-casters-hold-on-a-majordomo-add-with-magic-reflection.patch"
)
AREA_HOLD_PATCH = (
    ROOT
    / "patches"
    / "mod-playerbots"
    / "0021-majordomo-add-holds-also-apply-to-area-target-selection.patch"
)

# The core's log levels, as the `Logger.<name>` config value counts them.
LEVELS = {"FATAL": 1, "ERROR": 2, "WARN": 3, "INFO": 4, "DEBUG": 5, "TRACE": 6}
# The bridge's `log.<method>` calls, by the same names.
PY_LEVELS = {
    "critical": "FATAL",
    "error": "ERROR",
    "warning": "WARN",
    "info": "INFO",
    "debug": "DEBUG",
}

_LITERAL = r'"(?:[^"\\\n]|\\.)*"'
_CALL = re.compile(
    r"LOG_(" + "|".join(LEVELS) + r")\(\s*(" + _LITERAL + r")\s*,\s*"
    r"((?:" + _LITERAL + r"\s*)+)"
)
_PLACEHOLDER = re.compile(r"\{[^{}]*\}")


def log_calls(text):
    """Every (level, logger, format) a C++ source logs with a literal format.

    Adjacent string literals are one string to the compiler, so they are joined
    here too: the source wraps a format over several lines wherever it likes.
    """
    found = set()
    for m in _CALL.finditer(text):
        fmt = "".join(s[1:-1] for s in re.findall(_LITERAL, m.group(3)))
        found.add((m.group(1), m.group(2)[1:-1], fmt))
    return found


_PY_CALL = re.compile(
    r"\blog\.(" + "|".join(PY_LEVELS) + r")\(\s*((?:" + _LITERAL + r"\s*)+)"
)


def bridge_log_calls(text):
    """Every (level, logger, format) the bridge logs with a literal format on its `log`.

    `log` is the bridge's one module logger; the test that reads bridge.py
    checks that it is still `logging.getLogger("wow-overseer")`.
    """
    found = set()
    for m in _PY_CALL.finditer(text):
        fmt = "".join(s[1:-1] for s in re.findall(_LITERAL, m.group(2)))
        found.add((PY_LEVELS[m.group(1)], "wow-overseer", fmt))
    return found


def patch_added_text(text):
    """The lines a patch adds, without their leading plus sign."""
    return "\n".join(
        line[1:]
        for line in text.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )


class Line(NamedTuple):
    """One logging call: where it is, what it formats, and sample arguments."""

    source: str  # "module", "raid-door-fix", "reflect-patch", "area-hold-patch", or "bridge"
    level: str
    logger: str
    fmt: str
    args: tuple

    def rendered(self):
        if self.source == "bridge":
            return f"{self.logger} {self.level} " + self.fmt % self.args
        holes = _PLACEHOLDER.findall(self.fmt)
        if len(holes) != len(self.args):
            raise AssertionError(
                f"{len(holes)} placeholders but {len(self.args)} sample arguments: {self.fmt}"
            )
        values = iter(self.args)
        return _PLACEHOLDER.sub(lambda _m: str(next(values)), self.fmt)


def module(level, fmt, *args):
    return Line("module", level, "module.overseer", fmt, args)


def bridge(level, fmt, *args):
    return Line("bridge", level, "wow-overseer", fmt, args)


def bridge_info(fmt, *args):
    return bridge("INFO", fmt, *args)


class Pin(NamedTuple):
    """The calls that write a check's line, and the sibling lines it must ignore."""

    writers: tuple
    ignores: tuple = ()


SHIP = "Ship (The Lady Mehley)"
RAID_DOOR = "raid-under-quorum-at-door"
# RaidQuorumShortfall in the decree's exact fix produces this with five DPS
# assembled and the decree's 36-seat, 3-tank, 8-healer floor.
RAID_SHORTFALL = "5 of 5, short 31 seats, 3 tanks, 8 healers"
NOT_READ = "its way across was not read"
PARTY_SPLIT = (
    "overseer: '{}' is on map {} and its leader '{}' is on map {} - THE "
    "PARTY IS SPLIT ACROSS TWO MAPS AND THIS MEMBER IS NOT CROSSING: {}. "
    "`follow` cannot cross a map and an `at:` aim cannot name a coordinate "
    "on another one, so following, a catch-up walk, an escort and a WALKED "
    "dungeon run are blocked for it until it crosses; a run by the dungeon "
    "finder is not, because the finder takes a family in from wherever each "
    "member stands (Overseer.DungeonFinder.Default). AN ERRAND IT CAN RUN "
    "ALONE ON THIS MAP IS NOT BLOCKED EITHER: it may still be sent to an "
    "innkeeper, a vendor, a repairer or a trainer under its own aim, and "
    "binding at an innkeeper on its leader's continent is what lets its "
    "hearthstone bring it back (#241, #274, #289)"
)
BARRIER_SATISFIED = (
    "overseer: dungeon run BARRIER satisfied - all {} roster members "
    "alive, out of combat and within {:.0f}y of the staging point{}. ENTER "
    "takes them the last {}y to areatrigger {} and knocks for all of "
    "them at once, followers first and the leader last"
)
BARRIER_HOLDS = "overseer: dungeon run BARRIER holds - {}"
RUN_OVER = (
    "overseer: all {} roster members came back out through "
    "areatrigger {} and are on map {} - the run is over"
)


GUILD_RUN_QUEUED = (
    "overseer: GUILD FINDER RUN {} - '{}' leads '{}', '{}', '{}', '{}' into finder "
    "dungeon {} ('{}', map {}); after the role check the group is in state {}{}{}"
)
ARRIVAL_DECREE = "raid-order-seats-arrive-at-door"
RAID_PREP_CYCLE = (
    "raid prep: family '%s' cycle: mail pass, craft pass, "
    "guild bank deposit pass (%d member(s))"
)
RAID_WALK = (
    "overseer: raid run for family '{}' is walking '{}' to the {} door from map {}"
)


# DriveWadeOutOfLava's line, once per wade-out (mod-overseer issue 1834). The
# pattern names the head, so a follower's wade-out, the repeat line written
# beside it and the line for lava with no dry ground in reach are not counted.
LAVA_DECREE = "raid-head-lava-wade-outs-stop-at-the-repeat-cap"
LAVA_WADE = (
    "overseer: '{}' stands in lava at ({:.1f}, {:.1f}, {:.1f}) and walks "
    "{:.0f} yards to dry ground at ({:.1f}, {:.1f}, {:.1f}) (wow-overseer#2886)"
)
LAVA_WADE_PIN = Pin(
    writers=(
        module(
            "WARN", LAVA_WADE, "Grug", "-7620.3", "-1075.2", "160.1", "16",
            "-7605.0", "-1080.4", "166.8",
        ),
    ),
    ignores=(
        module(
            "WARN", LAVA_WADE, "Bork", "-7620.3", "-1075.2", "160.1", "16",
            "-7605.0", "-1080.4", "166.8",
        ),
        module(
            "WARN",
            "overseer: '{}' is in lava again {} s after its last wade-out "
            "(repeat {}): the dry ground it walks to has {:.0f} yards of dry "
            "ground measured round it (#1638)",
            "Grug", 11, 3, "12",
        ),
        module(
            "WARN",
            "overseer: '{}' stands in lava at ({:.1f}, {:.1f}, {:.1f}) and no dry "
            "ground was measured within {:.0f} yards (wow-overseer#2886)",
            "Grug", "-7620.3", "-1075.2", "160.1", "60",
        ),
    ),
)  # fmt: skip


def flight_report(**errand):
    """The second argument of the bridge's flight line, as flightlearn writes it."""
    return flightlearn.report(flightlearn.Errand(**errand))


# (decree id, observation name) -> the code that writes the line.
STRATHOLME_WAY_OUT = Pin(
    writers=(
        module(
            "INFO",
            "overseer: stratholme exit: door {}, way out {}",
            "closed",
            "button",
        ),
        module(
            "INFO",
            "overseer: stratholme exit: door {}, way out {}",
            "closed",
            "hearth",
        ),
        module(
            "INFO", "overseer: stratholme exit: door {}, way out {}", "open", "walk"
        ),
    ),
    ignores=(
        # No way out found is the same call with the word for no way.
        module(
            "INFO",
            "overseer: stratholme exit: door {}, way out {}",
            "closed",
            "none",
        ),
        module(
            "WARN",
            "overseer: stratholme exit: {} of '{}' still in the yard after {} "
            "minutes; the way out gives up and the ordinary drives take them",
            5,
            "Grug",
            20,
        ),
    ),
)

PINS = {
    ("majordomo-reflect-hold", "casters-held-on-a-magic-reflection-add"): Pin(
        writers=(
            Line(
                "reflect-patch",
                "INFO",
                "playerbots",
                "[MC] majordomo: {} casters holding, magic reflection on {}",
                (3, "Flamewaker Healer"),
            ),
        ),
    ),
    ("majordomo-reflect-hold", "area-target-hold-was-logged"): Pin(
        writers=(
            Line(
                "area-hold-patch",
                "INFO",
                "playerbots",
                "[MC] majordomo: area-target hold, caster magic reflection on {}",
                ("Flamewaker Healer",),
            ),
            Line(
                "area-hold-patch",
                "INFO",
                "playerbots",
                "[MC] majordomo: area-target hold, melee damage shield on {}",
                ("Flamewaker Elite",),
            ),
        ),
        ignores=(
            # The direct damage-target holding line must not satisfy the
            # area-target check: telling the two apart is the whole point.
            Line(
                "reflect-patch",
                "INFO",
                "playerbots",
                "[MC] majordomo: {} casters holding, magic reflection on {}",
                (3, "Flamewaker Healer"),
            ),
        ),
    ),
    (RAID_DOOR, "the-hold-warned-about-the-shortfall"): Pin(
        writers=(
            Line(
                "raid-door-fix",
                "WARN",
                "module.overseer",
                "overseer: raid run for family '{}' holds at the door - {}",
                ("Grug", RAID_SHORTFALL),
            ),
        ),
    ),
    (RAID_DOOR, "the-shortfall-was-logged"): Pin(
        writers=(
            # AI-REVIEW 2026-11-27 [nemotron-3.5-super-vl] 90f35a03 (Elder, PR #3344):
            # Verify the dedicated quorum warning in the decree's exact fix.
            Line(
                "raid-door-fix",
                "WARN",
                "module.overseer",
                "overseer: raid run for family '{}' ends the order - no quorum at the door ({})",
                ("Grug", RAID_SHORTFALL),
            ),
        ),
        ignores=(
            module(
                "INFO",
                "overseer: raid run for family '{}' released at {} - {}",
                "Grug",
                "ASSEMBLE",
                "no raid is ordered",
            ),
        ),
    ),
    (
        "raid-durability-before-each-boss",
        "the-lowest-durability-was-logged-before-an-encounter",
    ): Pin(
        writers=(
            module(
                "INFO",
                "overseer: raid run for family '{}': lowest durability {} {}%; "
                "{} seat(s) under the {}% floor (before encounter {})",
                "Grug",
                "Ugga",
                61,
                0,
                30,
                1,
            ),
        ),
        ignores=(
            module(
                "WARN",
                "overseer: raid run for family '{}': cannot log pre-pull "
                "durability for encounter {} - no readable seats",
                "Grug",
                1,
            ),
            module(
                "INFO",
                "overseer: raid run for family '{}' repair walk for '{}' - "
                "lowest durability {}%, floor {}%",
                "Grug",
                "Ugga",
                12,
                30,
            ),
        ),
    ),
    ("raid-straggler-summon-at-stone", "the-straggler-summon-was-logged"): Pin(
        writers=(
            module(
                "INFO",
                "overseer: raid run for family '{}' summons '{}' at the {} stone - '{}' "
                "clicks stone {} (minimum level {}) with '{}' on the portal, try {} of {}; "
                "the kind='summon' row carries source '{}'",
                "Grug",
                "Zug",
                "Blackrock Mountain",
                "Workwork",
                179585,
                48,
                "Ugga",
                1,
                3,
                "raid_stone summon Zug t1 1763400000",
            ),
        ),
    ),
    ("raid-straggler-summon-at-stone", "the-straggler-was-read-back-at-the-stone"): Pin(
        writers=(
            module(
                "INFO",
                "overseer: raid run for family '{}' - '{}' was summoned to the {} "
                "stone {} by '{}' and reads back on map {} at ({:.1f}, {:.1f}, "
                "{:.1f}), {:.0f}y from {}'s staging point",
                "Grug",
                "Zug",
                "Blackrock Mountain",
                179585,
                "Workwork",
                0,
                "-7524.2",
                "-1228.4",
                "285.7",
                "38",
                "Molten Core",
            ),
        ),
        ignores=(
            module(
                "WARN",
                "overseer: raid run for family '{}' - the summon of '{}' at the {} "
                "stone {} by '{}' did not bring it ({}); try {} of {}",
                "Grug",
                "Zug",
                "Blackrock Mountain",
                179585,
                "Workwork",
                "no verdict within 90s",
                1,
                3,
            ),
        ),
    ),
    ("molten-core-ten-seats-cross-the-door", "no-seat-was-refused-the-last-step"): Pin(
        writers=(
            module(
                "WARN",
                "overseer: raid run for family '{}' refuses to walk '{}' from "
                "the staging point onto areatrigger {}: no grounded step is "
                "proved; it stays here and retries",
                "Grug",
                "Frakk",
                3529,
            ),
        ),
        ignores=(
            # The step it does take, said once for each seat.
            module(
                "INFO",
                "overseer: raid run for family '{}' steps '{}' from the "
                "staging point onto areatrigger {}, so it is knocked back into "
                "{}",
                "Grug",
                "Frakk",
                3529,
                "Molten Core",
            ),
        ),
    ),
    (
        "molten-core-five-guild-seats-nobody-steers-cross",
        "the-five-guild-seats-took-the-last-step",
    ): Pin(
        writers=(
            module(
                "INFO",
                "overseer: raid run for family '{}' steps '{}' from the "
                "staging point onto areatrigger {}, so it is knocked back into "
                "{}",
                "Jug",
                "Stoneone",
                3529,
                "Molten Core",
            ),
        ),
        ignores=(
            # A seat of the family takes the same step under its own name.
            module(
                "INFO",
                "overseer: raid run for family '{}' steps '{}' from the "
                "staging point onto areatrigger {}, so it is knocked back into "
                "{}",
                "Jug",
                "Frakk",
                3529,
                "Molten Core",
            ),
            module(
                "WARN",
                "overseer: raid run for family '{}' refuses to walk '{}' from "
                "the staging point onto areatrigger {}: no grounded step is "
                "proved; it stays here and retries",
                "Jug",
                "Stoneone",
                3529,
            ),
        ),
    ),
    ("ubrs-ten-seat-run", "the-dungeon-brain-was-accepted-in-the-spire"): Pin(
        writers=(
            module(
                "INFO",
                "overseer: '{}' is inside map {} (run {}) - issuing 'dc on' as '{}': accepted{}",
                "Ugga",
                229,
                4,
                "Grug",
                "",
            ),
        ),
        ignores=(
            module(
                "WARN",
                "overseer: '{}' is inside map {} (run {}) - issuing 'dc on' as "
                "'{}': REFUSED (DcOnAction returned false). The reason is in the "
                "dungeon module's own log under 'DC command refused for {}'; "
                "retrying every {}s and staying quiet until it takes",
                "Ugga",
                229,
                4,
                "Grug",
                "Ugga",
                60,
            ),
            module(
                "INFO",
                # "raid run map" since mod-overseer 6ed78a5 (#1310), which
                # holds the brain on a raid door's dungeon-type map too.
                "overseer: '{}' is inside raid run map {} - the dungeon brain is "
                "held off until the family's raid run is in CLEAR; the raid "
                "holds where it stands",
                "Ugga",
                229,
            ),
        ),
    ),
    (
        "aimed-quest-complete-handin",
        "leader-selected-quest-from-own-log",
    ): Pin(
        writers=(
            module(
                "INFO",
                "overseer: '{}' now working quest {} ({}) - picked from its own "
                "log, nothing chosen and nothing in it serves the youngest",
                "Grug",
                233,
                "Coldridge Valley Mail Delivery",
            ),
            module(
                "INFO",
                "overseer: '{}' now working quest {} ({}) - picked from its own "
                "log because '{}' (level {}, the youngest) {} it and {} other "
                "member(s) have already finished it",
                "Grug",
                233,
                "Coldridge Valley Mail Delivery",
                "Ugga",
                42,
                "also holds",
                1,
            ),
        ),
        ignores=(
            module(
                "INFO",
                "overseer: '{}' now working quest {} ({}) - chosen by the council",
                "Grug",
                233,
                "Coldridge Valley Mail Delivery",
            ),
        ),
    ),
    (
        "aimed-quest-complete-handin",
        "the-complete-quest-was-handed-in-to-its-taker",
    ): Pin(
        writers=(
            module(
                "INFO",
                "overseer: '{}' handed chosen quest {} ({}) in to '{}' at {:.1f} yards",
                "Ugga",
                783,
                "A Threat Within",
                "Marshal McBride",
                "3.2",
            ),
        ),
        ignores=(
            module(
                "WARN",
                "overseer: '{}' tried to hand in chosen quest {} ({}) to '{}' and "
                "the core did not record the reward (status {})",
                "Ugga",
                783,
                "A Threat Within",
                "Marshal McBride",
                1,
            ),
        ),
    ),
    (
        "aimed-quest-complete-handin",
        "quest-reissues-stay-in-single-figures-over-the-observation",
    ): Pin(
        writers=(
            module(
                "INFO",
                "overseer: '{}' was already on quest {} ({}) by its own choice - "
                "re-issuing for the new errand so the objective pointer resets",
                "Ugga",
                783,
                "A Threat Within",
            ),
            module(
                "INFO",
                "overseer: '{}' was already on quest {} ({}) by its own choice - "
                "re-issuing for the new errand so the objective pointer resets",
                "Grug",
                233,
                "Coldridge Valley Mail Delivery",
            ),
        ),
    ),
    ("dungeon-member-leaves-and-rejoins", "stranded-rejoin-poll-was-logged"): Pin(
        writers=(
            module(
                "INFO",
                "overseer: dungeon run {} knocked on areatrigger {} for the {} "
                "stranded outside map {} - {} went back in this poll and the census "
                "is that much nearer complete",
                1,
                288,
                2,
                0,
                1,
            ),
        ),
    ),
    ("stratholme-exit-yard", "the-way-out-was-logged"): STRATHOLME_WAY_OUT,
    (
        "stratholme-restart-yard-recovery",
        "the-way-out-was-logged",
    ): STRATHOLME_WAY_OUT,
    (
        "gnomeregan-exit-hearth-on-cooldown",
        "the-lethal-road-was-refused-or-hearthed",
    ): Pin(
        writers=(
            module(
                "WARN",
                # Reworded in mod-overseer c4aea40 (#1216): it names which walk
                # was judged (ErrandRoadWalkWord) and the road it would walk.
                "overseer: '{}' is sent to '{}', {} yards off ({}), and no "
                "flight carried it. The road it would walk crosses {} unbroken "
                "yards of ground holding creatures ten or more levels above its "
                "party's youngest member (worst {}), so it is not walked - {} "
                "(#836, #1209)",
                "Grug",
                "Innkeeper Allison",
                1840,
                "a walk to a spawn",
                620,
                52,
                "wait for hearth",
            ),
            module(
                "WARN",
                "overseer: '{}' hearths to its bind beside '{}' instead "
                "of walking the road there (#836)",
                "Grug",
                "Innkeeper Allison",
            ),
        ),
        ignores=(
            # The lone-leg hearth of another ticket is not this trip's road check.
            module(
                "WARN",
                "overseer: '{}' hearths to its bind beside the family "
                "instead of walking the leg that {} (#697)",
                "Grug",
                "crosses a zone far above it",
            ),
        ),
    ),
    ("leader-boards-lady-mehley", "the-leader-stepped-aboard"): Pin(
        writers=(
            module(
                "INFO",
                "overseer: '{}' steps aboard '{}' at ({:.1f}, {:.1f}, {:.1f}) on "
                "map {}, {:.1f} yards from where he stands and {:.1f} from the berth - {}",
                "Grug",
                SHIP,
                "-4018.2",
                "-4722.4",
                "6.2",
                1,
                "3.1",
                "2.4",
                "58s of its stop left",
            ),
        ),
        ignores=(
            module(
                "INFO",
                "overseer: '{}' is {:.1f} yards from the berth for '{}', more than "
                "the {:.0f} a step aboard is taken from, so he closes on it first ({}) - {}",
                "Grug",
                "13.3",
                SHIP,
                "4",
                "walking",
                "58s of its stop left",
            ),
        ),
    ),
    ("leader-boards-lady-mehley", "the-leader-was-aboard-between-the-maps"): Pin(
        writers=(
            module(
                "INFO",
                "overseer: the leader '{}' is aboard '{}' between maps {} and {} - {}",
                "Grug",
                SHIP,
                1,
                0,
                "it sails",
            ),
        ),
        ignores=(
            module(
                "WARN",
                "overseer: '{}' is aboard '{}' at its dock on map {} and there is "
                "no surveyed ground off its deck within {:.0f} yards of him, so he "
                "stays aboard - {}",
                "Grug",
                SHIP,
                0,
                "12",
                "it waits",
            ),
        ),
    ),
    ("cross-map-party-split-is-reported", "each-follower-reports-the-split"): Pin(
        writers=(module("ERROR", PARTY_SPLIT, "Ugga", 1, "Zug", 0, NOT_READ),),
        # The same call about a split the other way round is not this one.
        ignores=(module("ERROR", PARTY_SPLIT, "Ugga", 0, "Zug", 1, NOT_READ),),
    ),
    ("deadmines-early-entrant-barrier", "barrier-names-the-early-entrant"): Pin(
        writers=(
            module(
                "INFO", BARRIER_SATISFIED, 5, "10", " or inside already (Zork)", 4, 78
            ),
            # The holds line's text is DungeonRunBarrierHolds: the blockers, then
            # "inside already, counted as staged: <names>".
            module(
                "INFO",
                BARRIER_HOLDS,
                "Ugga (24y out); inside already, counted as staged: Zork",
            ),
        ),
        ignores=(
            # A member inside but dead is a blocker, not staged, and the
            # pattern wants the name after "inside already".
            module("INFO", BARRIER_HOLDS, "Zork (dead, inside already)"),
            module("INFO", BARRIER_SATISFIED, 5, "10", "", 4, 78),
            module("INFO", BARRIER_HOLDS, "Zork (not seen)"),
        ),
    ),
    (
        "long-dungeon-exits-count-walking-progress",
        "maraudon-party-walks-out-through-trigger-3131",
    ): Pin(
        # areatrigger 3131 leads out to Desolace, map 1; the module prints that
        # map, so a line naming map 0 is one no run writes.
        writers=(module("INFO", RUN_OVER, 5, 3131, 1),),
        ignores=(
            module("INFO", RUN_OVER, 5, 288, 0),
            module("INFO", RUN_OVER, 5, 3131, 0),
        ),
    ),
    (
        "long-dungeon-exits-count-walking-progress",
        "uldaman-party-walks-out-through-trigger-288",
    ): Pin(
        writers=(module("INFO", RUN_OVER, 5, 288, 0),),
        ignores=(module("INFO", RUN_OVER, 5, 3131, 0),),
    ),
    (
        "razorfen-downs-exits-and-restarts-together",
        "all-five-walk-out-through-trigger-444",
    ): Pin(
        writers=(module("INFO", RUN_OVER, 5, 444, 0),),
        ignores=(module("INFO", RUN_OVER, 4, 444, 0),),
    ),
    # A bridge line, read by the judge because the decree is bridge-on.
    ("family-learns-unknown-flight-node", "the-flight-pass-asked-for-node-forty"): Pin(
        writers=(
            bridge(
                "INFO",
                "flight: leader=%s - %s",
                "Zug",
                flight_report(
                    aim="Bulkrek Ragefist", node=40, node_name="Gadgetzan", yards=2210.0
                ),
            ),
            # A pass whose town slot was held still chose node 40, and the
            # pattern counts that line too. That the node was learned is the
            # decree's taximask check, not this one.
            bridge(
                "INFO",
                "flight: leader=%s could not be aimed at the flight master "
                "teaching taxi node %d this pass, so the family's flight "
                "network does not grow and the next long trip is another walk",
                "Zug",
                40,
            ),
        ),
        ignores=(
            # A refused errand is logged as its refusal sentence alone, and no
            # refusal in flightlearn names a taxi node.
            bridge(
                "INFO",
                "flight: leader=%s - %s",
                "Zug",
                flight_report(refused="no flight master the family lacks is in reach"),
            ),
            bridge(
                "INFO",
                "flight: taxi node %d waits for the family's bags - %s",
                40,
                "two seats are full",
            ),
            bridge(
                "INFO",
                "flight: leader=%s - %s",
                "Zug",
                flight_report(aim="Bragok", node=41, node_name="Ratchet", yards=900.0),
            ),
        ),
    ),
    # The queue line of a guild finder run, which names the tank and the four
    # seats it leads. Written at WARN, so the world's module logger keeps it.
    ("guild-brd-keyed-wing", "the-guild-run-was-queued-with-five-named-seats"): Pin(
        writers=(
            module(
                "WARN",
                GUILD_RUN_QUEUED,
                7,
                "Grug",
                "Ugga",
                "Zug",
                "Workwork",
                "Hrunt",
                30,
                "blackrock-depths",
                230,
                3,
                "",
                "",
            ),
        ),
        ignores=(
            module(
                "WARN",
                GUILD_RUN_QUEUED,
                7,
                "Grug",
                "Ugga",
                "Zug",
                "Workwork",
                "Hrunt",
                34,
                "maraudon-orange",
                349,
                3,
                "",
                "",
            ),
            module(
                "WARN",
                "overseer: GUILD FINDER RUN {} ('{}', '{}') is over - {}: {}. {} death(s), {} "
                "of {} bosses, {}s inside",
                7,
                "Grug",
                "blackrock-depths",
                "cleared",
                "the finder finished",
                0,
                1,
                19,
                600,
            ),
        ),
    ),
    # The bridge's order line, then the module's per-seat walk line.
    (ARRIVAL_DECREE, "the-order-line-names-how-each-away-raider-arrives"): Pin(
        writers=(
            bridge_info(
                "%s",
                raidrun.arrival_line(
                    raidrun.MOLTEN_CORE,
                    [
                        {"name": "Grug", "how": raidrun.THERE, "by": ""},
                        {"name": "Zug", "how": raidrun.WALK, "by": ""},
                    ],
                ),
            ),
            bridge_info(
                "%s",
                raidrun.arrival_line(
                    raidrun.MOLTEN_CORE,
                    [
                        {"name": "Grug", "how": raidrun.THERE, "by": ""},
                        {"name": "Zug", "how": raidrun.SUMMON, "by": "Hrunt"},
                    ],
                ),
            ),
        ),
        ignores=(
            # Everyone at the door: nobody to name.
            bridge_info(
                "%s",
                raidrun.arrival_line(
                    raidrun.MOLTEN_CORE,
                    [{"name": "Grug", "how": raidrun.THERE, "by": ""}],
                ),
            ),
            # Another raid's order.
            bridge_info(
                "%s",
                raidrun.arrival_line(
                    raidrun.UPPER_SPIRE,
                    [{"name": "Zug", "how": raidrun.WALK, "by": ""}],
                ),
            ),
        ),
    ),
    (ARRIVAL_DECREE, "the-summoner-waits-on-call-at-the-stone"): Pin(
        # _log_on_call_lines (#2767) writes the plan's on-call sentence through
        # _log_changed, which formats "%s: %s" with the "guild jobs" prefix.
        writers=(
            bridge_info(
                "%s: %s",
                "guild jobs",
                "Swoleblood waits on call at the meeting stone at Blackrock Mountain",
            ),
        ),
        ignores=(
            # The siblings the same pass writes for a summoner not on call.
            bridge_info(
                "%s: %s",
                "guild jobs",
                "Swoleblood farms near the meeting stone at Blackrock Mountain "
                "between summons",
            ),
            bridge_info(
                "%s: %s",
                "guild jobs",
                "Swoleblood answers a summon at Blackrock Mountain",
            ),
            # Another line of the plan log that names a door.
            bridge_info(
                "guild jobs: %s: %d natural of %d placed; trades %s; doors %s",
                "Grug",
                3,
                5,
                "none",
                "Swoleblood Blackrock Mountain",
            ),
        ),
    ),
    ("raid-prep-mail-and-bank-cycle", "the-cycle-is-logged-naming-the-family"): Pin(
        writers=(bridge_info(RAID_PREP_CYCLE, "Grug", 5),),
        ignores=(
            # The report the plan's own wording gives, written only on a gap.
            bridge_info(
                "%s",
                raidprep.report(
                    raidprep.RaidPrepPlan(profession_gaps=(("Grug", "Alchemy", 1, 75),))
                ),
            ),
            bridge_info("%s", raidprep.report(raidprep.RaidPrepPlan(why_not="Nobody"))),
            # Another family's cycle.
            bridge_info(RAID_PREP_CYCLE, "Zug", 5),
        ),
    ),
    (ARRIVAL_DECREE, "a-raider-was-walked-to-the-door"): Pin(
        writers=(module("INFO", RAID_WALK, "Grug", "Zug", "Molten Core", 1),),
        ignores=(
            module("INFO", RAID_WALK, "Grug", "Zug", "Upper Blackrock Spire", 1),
            module(
                "INFO",
                "overseer: raid run for family '{}' goes in without {} raider(s) "
                "still away from the {} door: {}",
                "Grug",
                1,
                "Molten Core",
                "Zug",
            ),
        ),
    ),
    (LAVA_DECREE, "the-head-waded-out-of-lava"): LAVA_WADE_PIN,
    (LAVA_DECREE, "the-head-waded-out-at-most-four-times"): LAVA_WADE_PIN,
}


def under_level_refusal():
    members = [
        {"name": "Grug", "class_id": 1, "level": 60, "online": 1},
        {"name": "Ugga", "class_id": 5, "level": 49, "online": 1},
    ]
    lineup, _short = raidrun.lineup_for_order("moltencore", members, ["Grug", "Ugga"])
    return raidrun.seat_eligibility_refusal("moltencore", lineup, members)


ORDER_DECREE = "molten-core-order-refuses-unavailable"
QUEUE_LINE = "queue: %s: %s"
ACCEPTED_LINE = (
    "raid: %s ordered into %s - %d seats written in %d groups, %d job row(s) of %d. %s"
)
WITHHELD_ORDER = "withheld: " + under_level_refusal()
REFUSED_ORDER = bridge_info(QUEUE_LINE, "Grug's family", WITHHELD_ORDER)
ACCEPTED_ORDER = bridge_info(
    ACCEPTED_LINE, "Grug's family", "moltencore", 2, 1, 2, 2, ""
)
NO_JOBS_WRITTEN = bridge_info(
    ACCEPTED_LINE, "Grug's family", "moltencore", 2, 1, 0, 2, ""
)
OTHER_SEAT_REFUSED = bridge_info(
    QUEUE_LINE, "Grug's family", WITHHELD_ORDER.replace("Ugga", "Grog")
)
# The bag-room errand and a far member's own vendor aim (wow-overseer#2117).
FAR_DECREE = "same-map-far-member-gets-its-own-vendor-aim"
ERRAND_STARTS = (
    "town errand: starts%s - %s; the family goes to the mailbox at %s by %s%s"
)
CUT_OFF = (
    "town errand: %s is cut off %s with %s free slots (fewer than %d); its "
    "guarded self-contained vendor aim was set"
)
SAME_MAP_FAR = "3579 yards from the leader on the same map"
BRIDGE_PINS = {
    (ORDER_DECREE, "bridge-consumed-the-fixture-order"): Pin(
        writers=(REFUSED_ORDER, ACCEPTED_ORDER),
        ignores=(NO_JOBS_WRITTEN, OTHER_SEAT_REFUSED),
    ),
    (ORDER_DECREE, "refusal-names-the-under-level-approved-member"): Pin(
        writers=(REFUSED_ORDER,), ignores=(ACCEPTED_ORDER, OTHER_SEAT_REFUSED)
    ),
    (FAR_DECREE, "the-bag-room-errand-started"): Pin(
        writers=(
            bridge_info(
                ERRAND_STARTS, "", townerrand.BAG_PRESSURE_WHY,
                "at:0:-8829.6,598.2,96.1", "Stormwind", "",
            ),
        ),
        ignores=(
            bridge_info(
                ERRAND_STARTS, "", "bought gear waits in the mailbox for Og",
                "at:0:-8829.6,598.2,96.1", "Stormwind", "",
            ),
        ),
    ),
    (FAR_DECREE, "og-was-aimed-as-cut-off-on-the-same-map"): Pin(
        writers=(bridge_info(CUT_OFF, "Og", SAME_MAP_FAR, 0, 4),),
        ignores=(
            bridge_info(CUT_OFF, "Og", "on another map", 0, 4),
            bridge_info(CUT_OFF, "Grog", SAME_MAP_FAR, 0, 4),
        ),
    ),
}  # fmt: skip
FARM_LINE = "farm: %s %s: %s"
FARM_DWELL = bridge_info(
    FARM_LINE,
    "Zug's family",
    "wait",
    "dwelling at a mining skill spawn for 0 of 120 seconds so the bots gather it",
)
# A line that only begins a dwell is not one that lasted (#2482).
FARM_DWELLED = bridge_info(
    FARM_LINE,
    "Zug's family",
    "wait",
    "dwelling at a mining skill spawn for 90 of 120 seconds so the bots gather it",
)
FARM_HOP = bridge_info(
    FARM_LINE,
    "Zug's family",
    "hop",
    "hopping 80 yards to the next mining skill spawn in zone 17, 0 gathered so far",
)
FARM_NO_MATERIAL = bridge_info(
    "farm: %s end: job=%s names no material", "Zug's family", "farm"
)
FARM_PICK = bridge_info(
    "farm: %s picked %d %s (%d gathered, %d held)", "Zug's family", 3, "Mageroyal", 3, 3
)
FARM_PINS = {
    (
        "farm-dwells-and-picks-copper-ore",
        "the-bridge-logged-a-dwell-at-a-node",
    ): Pin(writers=(FARM_DWELLED,), ignores=(FARM_DWELL, FARM_HOP, FARM_NO_MATERIAL)),
    (
        "farm-dwells-and-picks-copper-ore",
        "the-family-hopped-after-the-dwell",
    ): Pin(writers=(FARM_HOP,), ignores=(FARM_DWELL, FARM_DWELLED, FARM_NO_MATERIAL)),
    ("farm-job-gathers-a-named-herb-and-ends", "the-bridge-logged-a-pick"): Pin(
        writers=(FARM_PICK,), ignores=(FARM_HOP, FARM_DWELL, FARM_NO_MATERIAL)
    ),
    # The party poll's grant to a family leader with no aim (mod-overseer #1521):
    # capped at none, so its sibling lines must not count as a grant.
    ("farm-family-leader-holds-with-no-aim", "grug-was-never-granted-new-rpg"): Pin(
        writers=(
            module(
                "WARN",
                "overseer: '{}' leads but did not carry `new rpg` - granting it, "
                "because a quest status nothing executes is a character standing "
                "in a field",
                "Grug",
            ),
        ),
        ignores=(
            module(
                "INFO",
                "overseer: '{}' leads a family waiting in town and has no errand "
                "- taking `new rpg` off so it stays with the family instead of "
                "travelling on a status of its own; a town errand hands it back",
                "Grug",
            ),
            module(
                "ERROR",
                "overseer: '{}' still does not carry `new rpg` after being "
                "granted it - the leader cannot be sent anywhere and the "
                "followers travel by following, so nobody will move",
                "Grug",
            ),
            module(
                "WARN",
                "overseer: '{}' leads but did not carry `new rpg` - granting it, "
                "because a quest status nothing executes is a character standing "
                "in a field",
                "Zrog",
            ),
        ),
    ),
}
ALL_PINS = PINS | BRIDGE_PINS | FARM_PINS

# Decrees whose header still says a criterion was narrowed for want of a
# positive log check, and why `at_least` does not restore it from this repo.
STILL_NARROWED = {
    # Bridge lines on a bridge-on decree, which the judge reads since #3062.
    # The line is written by the dungeon module, whose source is not in this repo.
    "blackfathom-gelihast-stranded-rescue": "dungeon module source not here",
    "brd-ale-run-rested-party": "dungeon module source not here",
    "brd-paladin-without-redemption": "dungeon module source not here",
    "deadmines-gunpowder-no-opener": "dungeon module source not here",
    # The orders this decree gives are not the roster errands whose lines name
    # the recipe, so no emitter can be tied to what the decree does.
    "trainer-recipe-and-vendor-manual": "the act does not reach a pinned emitter",
    # Nothing was narrowed here: the criterion only forbids a line.
    "family-boat-crossing": "forbids a line only",
}


class Unpinnable(NamedTuple):
    """Why a bounded check has no emitter this file can read."""

    kind: str  # one of UNPINNABLE_KINDS
    why: str


# Each reason a bounded check cannot be pinned from this repo. A line the
# bridge writes is not one of them: the bridge's source is here, so it is pinned.
CORE = "core line"
DUNGEON_MODULE = "dungeon module line"
NEWER_MODULE = "module commit newer than the pin"
# No source here writes it, and the decree does not say which outside one does.
OUTSIDE = "core or playerbots line"
UNPINNABLE_KINDS = {CORE, DUNGEON_MODULE, NEWER_MODULE, OUTSIDE}

# Bounded log checks whose line no source in this repo writes. Each is named
# with its reason so a new unpinned check is a red test, not a silent one. A
# NEWER_MODULE entry names the mod-overseer commit that added the wording: pin
# it (and delete it here) when the submodule pin reaches that commit.
UNPINNABLE = {
    (
        "individual-member-gathers-alone-in-band",
        "uzza-roams-alone-was-logged",
    ): Unpinnable(NEWER_MODULE, "mod-overseer 2aa4a0a (#1518)"),
    (
        "individual-member-gathers-alone-in-band",
        "uzza-did-not-lose-roam-grant",
    ): Unpinnable(NEWER_MODULE, "mod-overseer 2aa4a0a (#1518)"),
    (
        "alliance-brd-campaign-home",
        "alliance-named-home-refusal-was-recorded",
    ): Unpinnable(NEWER_MODULE, "mod-overseer c85d8a8 (#1401)"),
    ("brd-core-fragment-chest", "the-run-logged-a-fragment-loot"): Unpinnable(
        NEWER_MODULE, "mod-overseer 64eb9ea (#1464)"
    ),
    (
        "brd-fineous-ironfel-pickup",
        "the-module-opened-fineous-corpse-for-ironfel",
    ): Unpinnable(NEWER_MODULE, "mod-overseer 134f5d5 (#1455)"),
    (
        "cross-map-stranded-member-names-its-way",
        "each-follower-gets-the-bounded-reason-line",
    ): Unpinnable(NEWER_MODULE, "mod-overseer a68528d (#1369)"),
    (
        "ghost-healer-walk-hold-is-timed",
        "hostile-held-ghost-writes-timed-status",
    ): Unpinnable(NEWER_MODULE, "mod-overseer 40b1d97 (#1289)"),
    (
        "stratholme-yard-hearth-names-its-reason",
        "the-yard-hearth-line-names-the-yard",
    ): Unpinnable(NEWER_MODULE, "mod-overseer 1d7ab3e (#1280)"),
    (
        "molten-core-ten-seats-walk-from-the-stone-and-cross",
        "no-step-of-the-road-was-refused-for-a-wall",
    ): Unpinnable(NEWER_MODULE, "mod-overseer 7f356b19 (#2082)"),
    (
        "molten-core-ten-seats-walk-from-the-stone-and-cross-bonkers",
        "no-step-of-the-road-was-refused-for-a-wall",
    ): Unpinnable(NEWER_MODULE, "mod-overseer 7f356b19 (#2082)"),
    # The core's entities.player and movement.motionmaster loggers. The decree
    # sends them to the Console and Server appenders, not to the EphModule file
    # the judge reads, so as written these checks can never find the line.
    ("fall-death-logger-capture", "fall-damage-debug-line-is-present"): Unpinnable(
        CORE, "FALLDAMAGE debug line of the core's entities.player logger"
    ),
    ("fall-death-logger-capture", "motionmaster-movefall-line-is-present"): Unpinnable(
        CORE, "MoveFall line of the core's movement.motionmaster logger"
    ),
    (
        "open-world-tank-avoids-out-of-range-melee",
        "casting-creature-fight-started",
    ): Unpinnable(
        OUTSIDE,
        "no call in the pinned module, the patches or the bridge writes a line "
        "naming Azuregos casting",
    ),
}
_NARROWED_WORDS = re.compile(
    r"can only forbid|cannot demand presence|cannot require|is an exact count"
)


def shipped_decrees():
    for path in sorted(DECREE_DIR.glob("*.yaml")):
        if path.name != "anchors.yaml":
            yield path, loads(path.read_text(encoding="utf-8"))


def bounded_checks():
    """Log blocks for bounds that need an emitter, including scenario witnesses."""
    found = {}
    for _path, decree in shipped_decrees():
        for o in decree.get("observe") or []:
            expect = (o.get("log") or {}).get("expect") or {}
            if ("log" in o and o.get("role") == "precondition") or any(
                key in expect for key in lint.LOG_RANGE_KEYS
            ):
                found[(decree["id"], o["name"])] = o["log"]
    return found


class LogCallReaderTest(unittest.TestCase):
    SOURCE = """
        if (ok)
            LOG_INFO("module.overseer",
                     "overseer: '{}' was summoned to the {} "
                     "stone {} by '{}'",
                     name, stone, entry, clicker);
        else
            LOG_WARN("module.overseer", "overseer: no \\"stone\\" for '{}'", name);
    """

    def test_adjacent_literals_are_one_format(self):
        self.assertEqual(
            log_calls(self.SOURCE),
            {
                (
                    "INFO",
                    "module.overseer",
                    "overseer: '{}' was summoned to the {} stone {} by '{}'",
                ),
                ("WARN", "module.overseer", "overseer: no \\\"stone\\\" for '{}'"),
            },
        )

    def test_a_reworded_line_is_no_longer_found(self):
        want = (
            "INFO",
            "module.overseer",
            "overseer: '{}' was summoned to the {} stone {} by '{}'",
        )
        self.assertIn(want, log_calls(self.SOURCE))
        drifted = self.SOURCE.replace("was summoned to", "was called to")
        self.assertNotIn(want, log_calls(drifted))
        # The same words at another level or on another logger are not the line either.
        self.assertNotIn(want, log_calls(self.SOURCE.replace("LOG_INFO", "LOG_DEBUG")))
        self.assertNotIn(
            want, log_calls(self.SOURCE.replace('"module.overseer"', '"server"'))
        )

    def test_a_patch_is_read_by_the_lines_it_adds(self):
        patch = '--- a/x.cpp\n+++ b/x.cpp\n@@\n keep\n-    LOG_INFO("playerbots", "old {}", n);\n+    LOG_INFO("playerbots", "new {}", n);\n'
        self.assertEqual(
            log_calls(patch_added_text(patch)), {("INFO", "playerbots", "new {}")}
        )

    def test_a_rendered_line_fills_every_placeholder(self):
        line = module("INFO", "a {} b {:.1f} c", "x", "1.5")
        self.assertEqual(line.rendered(), "a x b 1.5 c")
        with self.assertRaises(AssertionError):
            module("INFO", "a {} b {}", "x").rendered()


def decrees_by_id():
    return {decree["id"]: decree for _path, decree in shipped_decrees()}


# Decrees whose criteria name a required line: the ones #3010 restored, and
# one written since with its line required from the start.
RESTORED = {
    "aimed-quest-complete-handin",
    "dungeon-member-leaves-and-rejoins",
    "gnomeregan-exit-hearth-on-cooldown",
    "guild-brd-keyed-wing",
    "leader-boards-lady-mehley",
    "majordomo-reflect-hold",
    "raid-durability-before-each-boss",
    "raid-order-seats-arrive-at-door",
    "raid-prep-mail-and-bank-cycle",
    # Not one of #3010's: written later with its quorum lines required.
    RAID_DOOR,
    "raid-straggler-summon-at-stone",
    "stratholme-exit-yard",
    "ubrs-ten-seat-run",
}


class RequiredLinesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checks = bounded_checks()
        cls.decrees = decrees_by_id()
        cls.bridge_text = BRIDGE.read_text(encoding="utf-8")
        cls.calls = {
            "module": log_calls(modsource.read(modsource.MODULE, errors="replace")),
            "reflect-patch": log_calls(
                patch_added_text(REFLECT_PATCH.read_text(encoding="utf-8"))
            ),
            "area-hold-patch": log_calls(
                patch_added_text(AREA_HOLD_PATCH.read_text(encoding="utf-8"))
            ),
            "bridge": bridge_log_calls(cls.bridge_text),
        }

    def lines(self):
        for key, pin in sorted(ALL_PINS.items()):
            for line in (*pin.writers, *pin.ignores):
                yield key, line

    def test_every_bounded_log_check_is_pinned_to_its_emitter(self):
        self.assertEqual(
            sorted(self.checks),
            sorted({*ALL_PINS, *UNPINNABLE}),
            "a log precondition or a check with at_least or at_most needs an entry in PINS naming "
            "the call that writes its line, or in UNPINNABLE naming why no source "
            "here writes it (and a stale entry must go)",
        )
        self.assertFalse(
            set(ALL_PINS) & set(UNPINNABLE), "pinned and unpinnable at once"
        )
        for key, reason in sorted(UNPINNABLE.items()):
            self.assertIn(reason.kind, UNPINNABLE_KINDS, key)
            self.assertTrue(reason.why.strip(), key)
        self.assertTrue(
            any("at_least" in c["expect"] for c in self.checks.values()),
            "no shipped decree requires a log line",
        )

    def test_each_pinned_wording_is_what_the_source_logs(self):
        for key, line in self.lines():
            if line.source == "raid-door-fix":
                continue  # checked against the exact fix, not the test checkout
            self.assertIn(
                (line.level, line.logger, line.fmt),
                self.calls[line.source],
                f"{key}: the {line.source} source no longer logs this at {line.level} "
                f"on {line.logger}; read the new wording and fix the decree's pattern",
            )

    def test_raid_door_warnings_are_emitted_at_hold_and_end(self):
        raid = loads((DECREE_DIR / f"{RAID_DOOR}.yaml").read_text(encoding="utf-8"))
        source = modsource.read_revision(raid["fix"]["commit"], modsource.MODULE)
        before_end, _, after_end = source.partition("if (step.quorumEnds)")
        _, hold, hold_block = before_end.rpartition(
            "else if (run.quorumShortSaid != step.shortfall)"
        )
        end_block, release, _ = after_end.partition("if (step.release)")
        self.assertTrue(hold, "the hold warning must use the measured shortfall")
        self.assertTrue(release, "the quorum-end block no longer precedes raid release")
        for name, block in (
            ("the-hold-warned-about-the-shortfall", hold_block),
            ("the-shortfall-was-logged", end_block),
        ):
            (line,) = PINS[(RAID_DOOR, name)].writers
            self.assertIn((line.level, line.logger, line.fmt), log_calls(block))

    def test_the_bridge_logs_on_one_logger_at_info(self):
        # bridge_log_calls names every `log.` call wow-overseer, and the level
        # check below needs the root level the bridge's main sets.
        self.assertIn('log = logging.getLogger("wow-overseer")', self.bridge_text)
        self.assertRegex(
            self.bridge_text, r"logging\.basicConfig\(level=logging\.INFO\b"
        )

    def test_each_writer_reaches_a_log_the_judge_reads(self):
        appender = "EphModule"
        self.assertIn(podpaths.LOG_NAME, submit.BASELINE[f"Appender.{appender}"])
        for key, pin in sorted(ALL_PINS.items()):
            for line in pin.writers:
                if line.source == "bridge":
                    # The bridge sidecar's log, which the judge reads on a
                    # bridge-on decree only; the bridge keeps INFO and above.
                    self.assertEqual(self.decrees[key[0]]["world"]["bridge"], "on", key)
                    self.assertGreaterEqual(LEVELS["INFO"], LEVELS[line.level], key)
                    continue
                setting = submit.BASELINE.get(f"Logger.{line.logger}")
                self.assertIsNotNone(
                    setting, f"{key}: no world sets Logger.{line.logger}"
                )
                level, _, appenders = setting.partition(",")
                self.assertIn(appender, appenders.split(), key)
                self.assertGreaterEqual(int(level), LEVELS[line.level], key)

    def test_a_bridge_line_is_in_what_the_judge_reads_for_its_decree(self):
        for key, pin in sorted(ALL_PINS.items()):
            bridge_lines = [ln for ln in pin.writers if ln.source == "bridge"]
            if not bridge_lines:
                continue
            decree = self.decrees[key[0]]
            with tempfile.TemporaryDirectory() as tmp:
                world_log = pathlib.Path(tmp) / podpaths.LOG_NAME
                bridge_log = pathlib.Path(tmp) / podpaths.BRIDGE_LOG_NAME
                world_log.write_text("world started\n", encoding="utf-8")
                for line in bridge_lines:
                    bridge_log.write_text(line.rendered() + "\n", encoding="utf-8")
                    read = judge.log_reader(decree, str(world_log), str(bridge_log))
                    self.assertIn(line.rendered(), read(), key)
                    # The same decree with the bridge off reads the world log only.
                    off = {**decree, "world": {**decree["world"], "bridge": "off"}}
                    read_off = judge.log_reader(off, str(world_log), str(bridge_log))
                    self.assertNotIn(line.rendered(), read_off(), key)

    def test_only_the_sent_flight_report_names_a_taxi_node(self):
        # The flight pin's sibling lines assume a refused errand's sentence
        # never names a taxi node, so the pattern cannot count a refusal.
        source = (ROOT / "flightlearn.py").read_text(encoding="utf-8")
        naming = [s for s in re.findall(_LITERAL, source) if "taxi node" in s]
        self.assertEqual(
            naming,
            ['"sending them to learn taxi node %d (%s), %d yards off, by aiming "'],
        )

    def test_the_raid_witnesses_use_the_headless_bridge_log(self):
        path = DECREE_DIR / (ORDER_DECREE + ".yaml")
        decree = loads(path.read_text(encoding="utf-8"))
        self.assertEqual(decree["world"]["bridge"], "on")
        self.assertIn('log = logging.getLogger("wow-overseer")', self.bridge_text)
        self.assertIn("logging.basicConfig(level=logging.INFO,", self.bridge_text)
        self.assertIn("%(name)s %(levelname)s %(message)s", self.bridge_text)
        with tempfile.TemporaryDirectory() as directory:
            env = {"EPH_LOGS_DIR": directory}
            world_log = pathlib.Path(podpaths.log_path(None, env))
            bridge_log = pathlib.Path(podpaths.bridge_log_path(env))
            world_log.write_text("world started\n", encoding="utf-8")
            bridge_log.write_text(REFUSED_ORDER.rendered() + "\n", encoding="utf-8")
            read = judge.log_reader(decree, world_log, bridge_log)
            key = (ORDER_DECREE, "bridge-consumed-the-fixture-order")
            self.assertRegex(read(), self.checks[key]["pattern"])

    def test_the_pattern_holds_on_the_line_as_logged_and_not_without_it(self):
        for key, pin in sorted(ALL_PINS.items()):
            log = self.checks.get(key)
            if log is None:
                continue  # reported by the pinning test
            pattern, expect = re.compile(log["pattern"]), log["expect"]
            self.assertIsNone(lint.log_bound_problem(expect), key)
            fewest, most = lint.log_bound_range(expect)
            for line in pin.writers:
                stamped = "2026-11-18 03:04:05 " + line.rendered()
                self.assertTrue(pattern.search(stamped), f"{key}: {stamped}")
                # As the judge counts: lines that match, against the bound.
                for n in range((most if most is not None else fewest) + 3):
                    text = "world started\n" + (stamped + "\n") * n
                    count = sum(1 for ln in text.splitlines() if pattern.search(ln))
                    self.assertEqual(count, n, key)
                    self.assertEqual(
                        judge.log_bound_holds(expect, count),
                        n >= fewest and (most is None or n <= most),
                        f"{key} at {n} lines",
                    )

    def test_the_pattern_ignores_the_sibling_lines(self):
        for key, pin in sorted(ALL_PINS.items()):
            log = self.checks.get(key)
            if log is None:
                continue
            pattern = re.compile(log["pattern"])
            for line in pin.ignores:
                self.assertFalse(
                    pattern.search(line.rendered()), f"{key}: {line.rendered()}"
                )

    def test_a_restored_decree_no_longer_says_the_line_is_not_asserted(self):
        pinned = {decree_id for decree_id, _name in ALL_PINS}
        self.assertLessEqual(RESTORED, pinned)
        self.assertFalse(RESTORED & set(STILL_NARROWED))
        # Every decree with a pinned line is read, not only the named ones, so
        # a decree pinned later cannot keep saying its line is not asserted.
        checked = pinned - set(STILL_NARROWED)
        self.assertLessEqual(RESTORED, checked)
        for path, decree in shipped_decrees():
            if decree["id"] not in checked:
                continue
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(_NARROWED_WORDS.search(text), path.name)
            for entry in decree["proves"]:
                self.assertNotIn("not asserted", entry["criterion"], path.name)

    def test_every_decree_still_narrowed_is_listed_with_its_reason(self):
        narrowed = {
            decree["id"]
            for path, decree in shipped_decrees()
            if _NARROWED_WORDS.search(path.read_text(encoding="utf-8"))
        }
        self.assertEqual(sorted(narrowed), sorted(STILL_NARROWED))


if __name__ == "__main__":
    unittest.main()
