"""The probes: one per merged fix, each proving its fix on the live realm (#4453).

A probe merges with its fix and ships in the image, so a bridge that runs the
probe runs the fix. fixpass.py reads them; `GET /api/v2/live-proof` lists them.

TO ADD ONE, in the pull request that carries the fix:

    Probe(
        pr=1234,                 # this pull request
        ticket=1200,             # the ticket it is for
        what="seats that sold a grey stack",       # what an effect row is
        covers="the seat sale rung alone; a vendor trip's sales are left out",
        chances=_rows("sell", "AND status <> 'pending'"),
        effects=_rows("sell", "AND status = 'applied'"),
        expect=at_least(6),      # or at_most(0) for a fault that must stop
        hours=12,                # the window, before and after, and the settle time
        before_chances=40,       # the two counts over the `hours` before the fix
        before=1,
    ),

1. Read the outcome where the realm records one, not only the action.
2. Count only what the fix's own path does. A probe wider than its fix reads NO
   EFFECT for a row another path wrote.
3. `chances` and `effects` each SELECT the columns `id`, `member` and `at`, one
   row per thing counted. `effects` is bounded by {since} and {until}, which are
   Unix seconds. A state that keeps no time of its own (a quest held now) can be
   a chance; read its `before_chances` just before the fix ships.
4. `python3 fixprobes.py 1234 "YYYY-MM-DD HH:MM"` prints both counts over the
   window before that time. Run them, and write the numbers down. When `before`
   already meets `expect`, the probe proves nothing and the test suite refuses it.
5. These run on the live realm's database: start each from an indexed column
   (`source`, `target_name`, `created_at`, a guid) inside the window.
6. overseer_death, overseer_raid_seat, characters and overseer_command each keep
   names in their own collation, so a join on a name names one with COLLATE.
7. Add the fix's rows to tests/test_fixprobes.py, before it and after it.

fixproof.py holds the verdicts and the rules. Every fix here is one of this
repository's: a fix in the module is not proven by a bridge start.
"""

from __future__ import annotations

import sys

import fixproof
from fixproof import Probe, at_least, at_most

_IN_WINDOW = (
    "o.created_at >= FROM_UNIXTIME({since}) AND o.created_at < FROM_UNIXTIME({until})"
)
_COMMANDS = "FROM overseer_command o WHERE o.source LIKE 'guildjobs:"


def _rows(action: str, also: str = "") -> str:
    """The rows one guild job action wrote in the window (idx_source_created)."""
    return (
        "SELECT o.id, o.target_name AS member, o.created_at AS at "
        + _COMMANDS
        + "%s:%%' AND %s %s" % (action, _IN_WINDOW, also)
    )


def _members(action: str, also: str = "") -> str:
    """As _rows, one row per member: its newest."""
    return (
        "SELECT MAX(o.id) AS id, o.target_name AS member, MAX(o.created_at) AS at "
        + _COMMANDS
        + "%s:%%' AND %s %s GROUP BY o.target_name" % (action, _IN_WINDOW, also)
    )


# A member that died in the two hours before is on the death loop's path
# (guildjobs.death_loop_hearth), whose hearth is #4461's to prove.
_NO_DEATH = (
    "AND NOT EXISTS (SELECT 1 FROM overseer_death d "
    "WHERE d.character_name = o.target_name COLLATE utf8mb4_unicode_ci "
    "AND d.created_at >= FROM_UNIXTIME({since}) - INTERVAL 2 HOUR "
    "AND d.created_at BETWEEN o.created_at - INTERVAL 2 HOUR AND o.created_at)"
)
_REFUSED_FOR_GOOD = 'AND o.result LIKE \'%"retry":"never"%\''
# The planner reads a day of rows (bridge._JOB_RECENT_SQL), so a refusal older
# than that is asked again by design. Twenty hours keeps clear of the edge. The
# source names the member, so matching it keeps the read on its index.
_ASKED_AGAIN = (
    "AND EXISTS (SELECT 1 FROM overseer_command a "
    "WHERE a.source = o.source AND a.command = o.command AND a.id < o.id "
    "AND a.created_at > o.created_at - INTERVAL 20 HOUR "
    'AND a.result LIKE \'%"retry":"never"%\')'
)
# Attunement to the Core is quest 7848 or 7487, one per faction.
#
# A guild run that got inside Blackrock Depths, once per raid seat in it that has
# the attunement quest or is done with it. `members` reads "Name:role:...,Name:".
_FRAGMENT_RUNS = (
    "SELECT r.id, c.name AS member, r.created_at AS at "
    "FROM overseer_guild_run r JOIN characters c "
    "ON CONCAT(',', r.members) LIKE CONCAT('%,', c.name, ':%') COLLATE utf8mb4_bin "
    "LEFT JOIN character_queststatus q "
    "ON q.guid = c.guid AND q.quest IN (7848, 7487) "
    "LEFT JOIN character_queststatus_rewarded w "
    "ON w.guid = c.guid AND w.quest IN (7848, 7487) "
    "WHERE r.keyword = 'blackrock-depths' AND r.seconds_inside > 0 "
    "AND r.created_at >= FROM_UNIXTIME({since}) "
    "AND r.created_at < FROM_UNIXTIME({until}) "
    "AND c.name IN (SELECT s.name COLLATE utf8mb4_bin FROM overseer_raid_seat s) "
)
# A boat or zeppelin asked for, by any planner: both verbs share the realm's cap.
_CROSSINGS = (
    "FROM overseer_command o WHERE (o.command LIKE 'cross-to-map %' "
    "OR o.command LIKE 'ride-to-stop %') AND " + _IN_WINDOW + " "
)

# Every hearth asked in the window, whichever pass wrote it.
_HEARTHS = (
    "SELECT o.id, o.target_name AS member, o.created_at AS at "
    "FROM overseer_command o WHERE o.kind = 'hearth' AND " + _IN_WINDOW
)
# A guild run a member's ask chose (guildsocial) that got inside in the window.
_ASKED_RUNS = (
    "SELECT r.id, r.proposer AS member, r.created_at AS at FROM overseer_guild_run r "
    "WHERE r.dungeon_by = 'ask' AND r.outcome IN "
    "('cleared', 'wiped', 'abandoned', 'timed out', 'stalled') "
    "AND r.created_at >= FROM_UNIXTIME({since}) "
    "AND r.created_at < FROM_UNIXTIME({until}) "
)
_COSTLY = (
    "%s.outcome IN ('wiped', 'abandoned', 'timed out', 'stalled') AND %s.deaths >= 5 "
)
# The same guild's costly losses at the same door, over when `r` was formed.
_LOST_BEFORE = (
    "FROM overseer_guild_run p WHERE p.guild = r.guild AND p.keyword = r.keyword AND "
    + _COSTLY % ("p", "p")
    + "AND p.ended_at <= r.created_at "
)
_LAST_CLEAR = (
    "COALESCE((SELECT MAX(c.ended_at) FROM overseer_guild_run c "
    "WHERE c.guild = r.guild AND c.keyword = r.keyword AND c.outcome = 'cleared' "
    "AND c.ended_at <= r.created_at), FROM_UNIXTIME(0))"
)
# The rule of guildrun.guild_doors, in SQL: two in a row since the last clear and
# within the week, the later one under 12 hours old.
_DOOR_SHOULD_REST = (
    "AND EXISTS (SELECT 1 "
    + _LOST_BEFORE
    + "AND p.ended_at > r.created_at - INTERVAL 12 HOUR) "
    + "AND (SELECT COUNT(*) "
    + _LOST_BEFORE
    + "AND p.ended_at > r.created_at - INTERVAL 168 HOUR AND p.ended_at > "
    + _LAST_CLEAR
    + ") >= 2"
)

PROBES = (
    Probe(
        pr=4439,
        ticket=4431,
        what="hearths refused because the member already stands at its bind",
        covers="the stood-still hearth (guildjobs.stood_still_step); a member that "
        "died in the two hours before is on the death loop's path and is left out",
        chances=_rows("hearth", _NO_DEATH),
        effects=_rows(
            "hearth",
            "AND o.result LIKE '%home is where the character already stands%' "
            + _NO_DEATH,
        ),
        expect=at_most(0),
        hours=12,
        before_chances=27,
        before=8,
    ),
    Probe(
        pr=4440,
        ticket=4431,
        what="seat destroys asked again after the world refused them for good",
        covers="the seat bag loop's destroy rung (guildjobs._seat_destroy_step)",
        chances="SELECT MAX(o.id) AS id, o.target_name AS member, "
        "MAX(o.created_at) AS at "
        + _COMMANDS
        + "seat-destroy:%' AND "
        + _IN_WINDOW
        + " "
        + _REFUSED_FOR_GOOD
        + " GROUP BY o.target_name, o.command",
        effects=_rows("seat-destroy", _ASKED_AGAIN),
        expect=at_most(0),
        hours=12,
        before_chances=14,
        before=41,
    ),
    Probe(
        pr=4442,
        ticket=4092,
        what="seats sent to walk to the attunement giver",
        covers="the walk's own allowance (guildjobs.ATTUNE_STEPS_PER_GUILD); the "
        "boat to the giver's continent keeps the shared one and is left out",
        chances="SELECT c.guid AS id, c.name AS member, NOW() AS at FROM characters c "
        "WHERE c.name IN (SELECT s.name COLLATE utf8mb4_bin FROM overseer_raid_seat s) "
        "AND c.level >= 55 AND c.map = 0 "
        "AND NOT EXISTS (SELECT 1 FROM character_queststatus q "
        "WHERE q.guid = c.guid AND q.quest IN (7848, 7487)) "
        "AND NOT EXISTS (SELECT 1 FROM character_queststatus_rewarded r "
        "WHERE r.guid = c.guid AND r.quest IN (7848, 7487))",
        effects=_members("attune-walk"),
        expect=at_least(13),
        hours=12,
        before_chances=25,
        before=9,
    ),
    Probe(
        pr=4444,
        ticket=4092,
        what="seats that took or handed in the attunement quest at its giver",
        covers="the walk a seat starts when its own step is refused "
        "(guildjobs.attune_instead), by its outcome; the rows do not say which rung "
        "sent the seat, so #4442's walks count here too. Two other faults lower the "
        "count, and neither is the walk's: a bridge restart drops the ask at the end "
        "of a walk, so a seat arrives and is asked nothing (#4458), and a seat can "
        "lose the quest after taking it until the module's fix is on the realm",
        chances=_members("attune-walk"),
        effects=_members(
            "attune",
            'AND (o.result LIKE \'%"outcome":"taken"%\' '
            'OR o.result LIKE \'%"outcome":"handed in"%\')',
        ),
        expect=at_least(8),
        hours=24,
        before_chances=11,
        before=6,
    ),
    Probe(
        pr=4445,
        ticket=4400,
        what="class quests past the classic level cap that a seat handed in",
        covers="the hand-in of a complete late class quest (classquest.handins over "
        "Book.late); a class quest inside the cap is left out",
        chances="SELECT q.quest AS id, c.name AS member, NOW() AS at "
        "FROM characters c JOIN character_queststatus q ON q.guid = c.guid "
        "JOIN acore_world.quest_template t ON t.ID = q.quest "
        "JOIN acore_world.quest_template_addon a ON a.ID = q.quest "
        "WHERE c.name IN (SELECT s.name COLLATE utf8mb4_bin FROM overseer_raid_seat s) "
        "AND q.status = 1 AND a.AllowableClasses <> 0 "
        "AND t.MinLevel BETWEEN 46 AND 60",
        effects=_rows(
            "classquest",
            'AND o.result LIKE \'%"outcome":"handed in"%\' '
            "AND CAST(SUBSTRING_INDEX(o.command, 'turnin quest:', -1) AS UNSIGNED) "
            "IN (SELECT t.ID FROM acore_world.quest_template t "
            "JOIN acore_world.quest_template_addon a ON a.ID = t.ID "
            "WHERE a.AllowableClasses <> 0 AND t.MinLevel BETWEEN 46 AND 60)",
        ),
        expect=at_least(1),
        hours=24,
        before_chances=9,
        before=0,
    ),
    Probe(
        pr=4446,
        ticket=4101,
        what="runs whose attunement seeker now has the Core Fragment",
        covers="the door opener a Blackrock Depths party seats beside a seeker "
        "(guildsocial._with_opener), by its outcome; a run that never got inside is "
        "left out. That an opener was seated proves nothing: parties held a rogue "
        "who opens the gate before the fix too",
        chances=_FRAGMENT_RUNS + "AND (q.guid IS NOT NULL OR w.guid IS NOT NULL)",
        effects=_FRAGMENT_RUNS + "AND (q.status = 1 OR w.guid IS NOT NULL)",
        expect=at_least(1),
        hours=72,
        before_chances=3,
        before=0,
    ),
    Probe(
        pr=4459,
        ticket=4454,
        what="crossings refused because the realm already runs all it allows",
        covers="every planner that asks for a boat (classquest.CrossSlots). A chance "
        "is a member that asked, not an ask: the fix makes fewer asks. Whether as "
        "many still land is not read here",
        chances="SELECT MAX(o.id) AS id, o.target_name AS member, "
        "MAX(o.created_at) AS at " + _CROSSINGS + "GROUP BY o.target_name",
        effects="SELECT o.id, o.target_name AS member, o.created_at AS at "
        + _CROSSINGS
        + "AND o.result LIKE '%as many crossings as it allows%'",
        expect=at_most(24),
        hours=24,
        before_chances=91,
        before=250,
    ),
    Probe(
        pr=4461,
        ticket=4431,
        what="hearths of any pass refused because the member stands at its bind",
        covers="every writer of a hearth row (bridge._hearth_goes_nowhere) and every "
        "rung that plans one (guildjobs.stone_step); #4439's own rows count here "
        "too. One day of the week before the fix had none, so it reads two days",
        chances=_HEARTHS,
        effects=_HEARTHS
        + " AND o.result LIKE '%home is where the character already stands%'",
        expect=at_most(0),
        hours=48,
        before_chances=2320,
        before=33,
    ),
    Probe(
        pr=4462,
        ticket=4457,
        what="guild runs lost at 5 deaths or more in a door that should rest",
        covers="the doors a guild's members may ask for (guildsocial._rests), by the "
        "runs that came of the asks; a guild with no other door still goes, and an "
        "ask open when the rest began still forms, so a few are expected. A changed "
        "dungeon module ends a rest that this SELECT still counts",
        chances=_ASKED_RUNS,
        effects=_ASKED_RUNS + "AND " + _COSTLY % ("r", "r") + _DOOR_SHOULD_REST,
        expect=at_most(6),
        hours=48,
        before_chances=158,
        before=27,
    ),
)

if __name__ == "__main__":
    sys.exit(fixproof.main(PROBES))
