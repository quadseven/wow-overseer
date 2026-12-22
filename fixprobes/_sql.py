"""The SQL more than one probe is built from (#4453).

A piece one probe alone uses stays in that probe's file. Change a piece here only
when every probe that uses it should read differently.
"""

IN_WINDOW = (
    "o.created_at >= FROM_UNIXTIME({since}) AND o.created_at < FROM_UNIXTIME({until})"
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
