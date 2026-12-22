"""The SQL more than one probe is built from (#4453).

A piece one probe alone uses stays in that probe's file. Change a piece here only
when every probe that uses it should read differently.
"""

IN_WINDOW = (
    "o.created_at >= FROM_UNIXTIME({since}) AND o.created_at < FROM_UNIXTIME({until})"
)
# The walks to a creature's spawn in the window, whoever asked for them, with the
# member (c), the spawn (cr) and its faction template (f) joined on. A probe adds
# the source it reads.
CREATURE_WALKS = (
    "SELECT o.id, o.target_name AS member, o.created_at AS at "
    "FROM overseer_command o "
    "JOIN characters c ON c.name = o.target_name "
    "JOIN acore_world.creature cr ON cr.guid = CAST(SUBSTRING_INDEX("
    "o.command, 'walk-to-spawn creature:', -1) AS UNSIGNED) "
    "JOIN acore_world.creature_template ct ON ct.entry = cr.id "
    "JOIN acore_world.factiontemplate_dbc f ON f.ID = ct.faction WHERE " + IN_WINDOW
)
# Those of CREATURE_WALKS whose creature attacks the member's side.
TO_THE_OTHER_SIDE = (
    " AND (f.EnemyGroup & CASE WHEN c.race IN (1, 3, 4, 7, 11) THEN 2 ELSE 4 END) <> 0"
)
COMMANDS = "FROM overseer_command o WHERE o.source LIKE 'guildjobs:"


def rows(action: str, also: str = "") -> str:
    """The rows one guild job action wrote in the window (idx_source_created)."""
    return (
        "SELECT o.id, o.target_name AS member, o.created_at AS at "
        + COMMANDS
        + "%s:%%' AND %s %s" % (action, IN_WINDOW, also)
    )


def members(action: str, also: str = "") -> str:
    """As rows, one row per member: its newest."""
    return (
        "SELECT MAX(o.id) AS id, o.target_name AS member, MAX(o.created_at) AS at "
        + COMMANDS
        + "%s:%%' AND %s %s GROUP BY o.target_name" % (action, IN_WINDOW, also)
    )


def refused_walks(sentence: str) -> str:
    """The class trainer walks in the window whose answer holds the module's
    `sentence` (as SQL text, its quotes doubled). Found by (kind, status,
    updated_at); no row is updated before it is made."""
    return (
        "SELECT o.id, o.target_name AS member, o.created_at AS at "  # noqa: S608 - the probes' own constants
        "FROM overseer_command o WHERE o.source LIKE 'guildtrain:%%' "
        "AND o.kind = 'cast' AND o.status IN ('error', 'unchanged') "
        "AND o.updated_at >= FROM_UNIXTIME({since}) "
        "AND o.result LIKE '%%%s%%' AND %s " % (sentence, IN_WINDOW)
    )


def refused_again(sentence: str) -> str:
    """Those of refused_walks with the same answer in the day before them, at the
    same level, from the same map and at most 25 yards off on each axis, with no
    walk that went well between the two. Read by member through (source,
    created_at)."""
    return refused_walks(sentence) + (
        "AND EXISTS (SELECT 1 FROM overseer_command x WHERE x.source = o.source "  # noqa: S608 - the probes' own constants
        "AND x.created_at > o.created_at - INTERVAL 24 HOUR "
        "AND x.created_at <= o.created_at AND x.id < o.id "
        "AND x.status IN ('error', 'unchanged') AND x.target_arg = o.target_arg "
        "AND x.result LIKE '%%%s%%' AND %s = %s AND %s "
        "AND NOT EXISTS (SELECT 1 FROM overseer_command y WHERE y.source = o.source "
        "AND y.created_at >= x.created_at AND y.created_at <= o.created_at "
        "AND y.id > x.id AND y.id < o.id AND y.status = 'applied'))"
        % (
            sentence,
            _answer("x", "map"),
            _answer("o", "map"),
            " AND ".join(
                "ABS(%s - %s) <= 25" % (_answer("o", axis), _answer("x", axis))
                for axis in ("from.x", "from.y", "from.z")
            ),
        )
    )


def _answer(row: str, path: str) -> str:
    """One field of a row's answer, NULL when the answer is not JSON."""
    answer = row + ".result"
    field = "'$.%s'" % path
    return "CASE WHEN JSON_VALID(%s) THEN JSON_EXTRACT(%s, %s) END" % (
        answer,
        answer,
        field,
    )
