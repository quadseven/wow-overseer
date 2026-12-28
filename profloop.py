"""The profession loop: gather, town, craft, train, and gather again (#2419).

WHY IT EXISTS. Each half of a profession session already works on its own:
`craft_rhythm` alternates gathering and crafting while a family is on one of
those two jobs, the town errand (townerrand.py) sells, banks, sorts and reads
the mail, and the learn errands buy a rank or a trainer recipe. Nothing moved a
family from one half to the next, so a person switched the job at every
boundary. This module is that switch, for a family an operator names.

THE PHASES, each with a measured entry and exit:

    GATHER  job quest, or farm:<trade> once the farm job is wired (#2417).
            -> TOWN   a member below TOWN_FREE_SLOTS free bag slots, or
                      GATHER_SECONDS spent (the haul goes to the bank).
            -> TOWN   after GATHER_MIN_SECONDS, every crafter holds reagents
                      for READY_CASTS casts and the mail or a bank holds more.
            -> CRAFT  the same, with nothing to fetch in town.
    TOWN    the town errand runs with LOOP_WHY as its reason (no cooldown).
            -> next   the errand ends, did not start within TOWN_START_SECONDS,
                      or TOWN_SECONDS pass.
    CRAFT   job craft, while a crafter's reagent plan (reagentplan.py) has a
            cast in the bags.
            -> next   no crafter has a cast left (after CRAFT_MIN_SECONDS), or
                      CRAFT_SECONDS pass.
    TRAIN   job train, while a rank or a trainer recipe is due and paid for.
            -> GATHER nothing is due, or TRAIN_SECONDS pass.

    "next" after TOWN is CRAFT when a crafter has a cast in the bags, else
    TRAIN when something is due, else GATHER. After CRAFT it is TRAIN or GATHER.

ONE OWNER OF THE JOB COLUMN. While a family is in the loop, this is the only
pass that writes its job outside a dungeon. The other writers (the craft
rhythm, the skill goal, the activity choice, the attunement step and the
leveling route) ask `enabled_for` and stand down. Two writers are let through
on purpose: the campaign queue and a dungeon run come first, and the loop waits
for them (`Facts.queue_owns`, `Facts.in_run`), and GATHER gives way to the walk
to Lothos Riftwaker (`walk_first`); and the town errand writes
`town run` and gives it back, which the TOWN phase expects. Any other job found
on a member is set back to the phase's job, at most once per REASSERT_SECONDS,
and said.

FAMILY-WIDE TODAY, PER MEMBER LATER. Jobs are family-wide until individual mode
(#2426) ships. `decide` reads its facts as maps keyed by member name and asks
nothing about the family beyond them, so individual mode can call it once per
member with that member's facts and its own State.

OFF BY DEFAULT. PROFESSION_LOOP names the families in the loop, comma-separated
(family keys, as overseer_roster.family holds them); empty means none.

PURE MODULE: no MySQL, no clock, no Discord. The caller passes `now`.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace

import bag_pressure
import craft_rhythm
import farmjob
import jobs
import reagentplan

# Cloth tiers and cooking meats from craft_rhythm.GATHERED that drop directly
# from creatures rather than herb/ore nodes.
_KILL_DROP_SPELLS = (
    # Cooking meats (exclude 18243 Raw Nightfin Snapper, which is fished).
    2538,
    2540,
    8607,
    2545,
    3397,
    15855,
    24801,
    # Tailoring bolts (cloth tiers; First Aid spells share the same entries).
    2963,
    2964,
    3839,
    3865,
    18401,
)
KILL_DROP_ENTRIES = frozenset(
    reagent.entry
    for spell in _KILL_DROP_SPELLS
    for reagent in craft_rhythm.GATHERED[spell]
) | frozenset(
    # Leather a leatherworker eats: a skinning drop, farmed off beasts (#2502).
    reagent.entry
    for reagents in craft_rhythm.GATHERED.values()
    for reagent in reagents
    if reagent.entry in farmjob.SKIN_DROPS
)

ENV_SWITCH = "PROFESSION_LOOP"
SOURCE = "overseer:loop"

GATHER = "gather"
TOWN = "town"
CRAFT = "craft"
TRAIN = "train"
PHASES = (GATHER, TOWN, CRAFT, TRAIN)

# Every town errand the loop starts says this first; townerrand.steps_for gives
# it the bag-room step order (vendor, bank, tidy first).
LOOP_WHY = "profession loop: "

# MEASURED ON THE DEV REALM, 2026-11-13. After a full town errand the two
# families stood at 13 to 26 free bag slots per member (Grug's 15 to 26, Zug's
# 13 to 25), and both families' banks were down to their last 2 slots. A target
# at or above 13 would send the fullest member straight back to town; 8 leaves
# a gathering trip room for five or more new stacks per member and still goes
# to town well before the vendor trigger of 3 (bag_pressure).
TOWN_FREE_SLOTS = 8
# The operator's time box for one gathering stretch.
GATHER_SECONDS = 6 * 3600.0
# A gathering stretch is never cut shorter than this by "the reagents are in
# hand", so a family is not sent back and forth across a field's edge.
GATHER_MIN_SECONDS = 20 * 60.0
# The town errand's own ceiling is an hour (townerrand.TOTAL_SECONDS), plus up
# to 20 minutes for its walk (GO_SECONDS); this outlasts both.
TOWN_SECONDS = 90 * 60.0
# The errand pass runs every couple of minutes; one that has not begun in ten
# has a reason not to (the head out of the world, a trade turn), so the loop
# moves on and says so rather than wait for the ceiling.
TOWN_START_SECONDS = 10 * 60.0
CRAFT_SECONDS = 90 * 60.0
CRAFT_MIN_SECONDS = 5 * 60.0
# One refresh of the saved bags, a little over one loop cycle: after a town
# visit that fetched reagents the loop waits this long for the bags to show
# them before it judges whether anyone can cast.
BAGS_REFRESH_SECONDS = 150.0
TRAIN_SECONDS = 45 * 60.0
# A rank or recipe that falls due mid-gather pulls the family to the trainers
# once this much gathering has passed, so a due item that keeps coming back
# does not cut every gathering stretch short (#2501).
GATHER_TRAIN_SECONDS = 60 * 60.0
REASSERT_SECONDS = 10 * 60.0
# THE QUEUED-RUN SLICE. While a campaign run is queued for a family, the loop
# may hold the family (a trade turn, a questing pace, a released bag hold all
# hand it the job) for at most this long. Past it the loop yields, and the
# queue's dungeon job stands until the run opens or the queue's own stall
# breaker fires. With no run queued the loop is unbounded, as it always was.
QUEUED_SLICE_SECONDS = 20 * 60.0
# The job a member out of reach of the queued run's door is given instead of a
# far farm job: it roams where it stands, and the family stays together.
QUEUED_FALLBACK = "quest"
# "Reagents for the next crafts in hand" is the craft rhythm's own stocked bar.
READY_CASTS = craft_rhythm.STOCK_CASTS

# A TOWN VISIT THAT DID NOT LIFT A MEMBER'S BAGS IS NOT REPEATED FOR THAT MEMBER.
# Every stack such a member carries is one a vendor will not buy (kept, a trade
# tool, a quest item, or routed to a bank that is out of reach), so the next
# visit changes nothing either, and the loop went gather -> town -> gather ->
# town for hours (the bag-floor release counts these visits). The
# member is left out of the low-bag trigger until its bags rise to the bar on
# their own, or this long has passed and the visit is tried once more.
FRUITLESS_SECONDS = 2 * 3600.0

# The trades a farm job can name (#2417; skinning is the creature-field
# slice, #2416), in the order a tie is broken.
FARM_TRADES = ("mining", "herbalism", "skinning")


def families(env=None) -> frozenset:
    """The family keys PROFESSION_LOOP names; empty when it is unset."""
    raw = (os.environ if env is None else env).get(ENV_SWITCH, "")
    return frozenset(part.strip() for part in str(raw).split(",") if part.strip())


def enabled_for(key, env=None) -> bool:
    """Whether the family `key` is in the loop."""
    return bool(key) and str(key) in families(env)


@dataclass(frozen=True)
class CrafterPlan:
    """What the loop read for one crafter: the recipe chosen for it (0 for
    none), whether reagentplan judged that recipe, and the casts in the bags."""

    spell: int = 0
    judged: bool = False
    casts: int = 0


def choose_spells(names, rhythm: dict, standing: dict) -> dict:
    """name -> the recipe the loop plans for it.

    The craft rhythm's choice first; when it left none (the rhythm has not run
    for that member, or chose nothing) the roster's standing craft errand
    stands in, so a crafter is never read as having no recipe while its row
    names one (#2501)."""
    out = {}
    for name in names:
        spell = int((rhythm or {}).get(name) or 0) or int(
            (standing or {}).get(name) or 0
        )
        if spell:
            out[name] = spell
    return out


def crafters_line(plans: dict) -> str:
    """One clause per crafter: the recipe, whether it was judged, its casts."""
    parts = []
    for name, plan in sorted((plans or {}).items()):
        if not plan.spell:
            parts.append("%s has no recipe chosen" % name)
        elif not plan.judged:
            parts.append(
                "%s spell %d is not judged (no reagent table)" % (name, plan.spell)
            )
        else:
            parts.append(
                "%s spell %d judged %d cast(s)" % (name, plan.spell, plan.casts)
            )
    return "; ".join(parts)


@dataclass(frozen=True)
class State:
    """One family's place in the loop. `since` is when the phase began;
    `asserted` when the loop last wrote a job; `town_seen` whether the town
    errand was seen under way during this TOWN phase."""

    phase: str = ""
    since: float = 0.0
    asserted: float = 0.0
    town_seen: bool = False
    # name -> free slots read when the family went to town for low bags.
    entered: tuple = ()
    # Members a town visit left no roomier than it found them. They do not
    # send the family back to town (see FRUITLESS_SECONDS).
    fruitless: tuple = ()
    # (name, when that member was found fruitless): each member expires on its
    # own clock, so a later visit adding another name never extends an earlier one.
    fruitless_stamps: tuple = ()
    # When the loop first held a family that had a run queued ('' when no run
    # is queued), and whether it has yielded the slice for that run.
    queued_since: float = 0.0
    yielded: bool = False


@dataclass(frozen=True)
class Facts:
    """What `decide` reads. Every map is keyed by member name.

    `casts`: casts each crafter's reagent plan has in the bags, for crafters
    whose recipe reagentplan judges. `fetch`: crafters whose short reagents
    all come from a bank, the mail, the guild bank or a vendor. `train_due`:
    the ranks and trainer recipes due and paid for. `errand_*`: the town
    errand, on the same monotonic clock as `now`.
    """

    now: float
    jobs: dict = field(default_factory=dict)
    free_slots: dict = field(default_factory=dict)
    mail_waiting: tuple = ()
    casts: dict = field(default_factory=dict)
    fetch: tuple = ()
    train_due: dict = field(default_factory=dict)
    plans: dict = field(default_factory=dict)
    errand_active: bool = False
    errand_ended: float = 0.0
    errand_why: str = ""
    in_run: bool = False
    queue_owns: bool = False
    # A campaign run is queued or active for this family, whoever holds the job.
    run_queued: bool = False
    trade_turn: bool = False
    gather_job: str = "quest"
    gather_why: str = ""
    # The walk to Lothos Riftwaker waits for nothing but the family's job, so
    # GATHER keeps nobody on a farm order (`walk_first`).
    walk_due: bool = False
    # name -> kill-drop job that crafter's own plan needs (#2502); read only
    # by an individual family's gather phase.
    member_orders: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Step:
    """`decide`'s answer. `job` is the job to write now ('' for none);
    `ask_town` the reason to hand the town errand ('' for none); `line` the
    sentence to log ('' for nothing new); `moved` whether the phase changed."""

    state: State
    job: str = ""
    ask_town: str = ""
    line: str = ""
    moved: bool = False
    yielded: bool = False  # the queued-run slice ended on this step


def _kill_drop_gap(p):
    """(key, job, why) for one plan's biggest non-town kill-drop gap, or None.

    A `Short` and a THIN reagent (#2502) both count. `key` sorts the biggest
    gap first and breaks ties by entry then crafter name.
    """
    if not getattr(p, "judged", False):
        return None
    best = None
    for s in tuple(getattr(p, "shorts", ()) or ()) + tuple(
        getattr(p, "thin", ()) or ()
    ):
        if s.reagent.vendor:
            continue
        if s.source not in (reagentplan.GATHER, reagentplan.AUCTION):
            continue
        entry = int(s.reagent.entry)
        if entry not in KILL_DROP_ENTRIES:
            continue
        job = "farm:%d" % entry
        if not jobs.can_set(job):
            continue
        shortage = max(1, int(s.reagent.per_cast) - int(s.have.bags))
        key = (-shortage, entry, str(p.name))
        if best is None or key < best[0]:
            why = "%s is short of %s (need %d, bags %d)" % (
                p.name,
                s.reagent.label,
                int(s.reagent.per_cast),
                int(s.have.bags),
            )
            best = (key, job, why)
    return best


def _kill_drop_short(plans):
    """(job, why) for the first non-town kill-drop reagent shortage, or None."""
    items = plans.values() if isinstance(plans, dict) else (plans or ())
    best = None
    for p in items:
        gap = _kill_drop_gap(p)
        if gap is not None and (best is None or gap[0] < best[0]):
            best = gap
    if best is None:
        return None
    return best[1], best[2]


def member_kill_drops(plans) -> dict:
    """{crafter: (job, why)}: each crafter's own kill-drop order (#2502).

    The family-wide `gather_job` names the one biggest gap for everybody. An
    individual family hands each member its own instead, so the tailor goes
    for silk while the smith mines, the same rule per crafter.
    """
    items = plans.values() if isinstance(plans, dict) else (plans or ())
    out = {}
    for p in items:
        gap = _kill_drop_gap(p)
        if gap is not None:
            out[str(p.name)] = (gap[1], gap[2])
    return out


def gather_job(skills: dict, plans=None) -> tuple:
    """(job, why) for the GATHER phase, from name -> {trade: value} and plans.

    A crafter's non-town kill-drop shortage (`farm:<entry>`) comes first so a
    tailor or cook short on cloth or meat farms what it actually lacks. When
    no kill-drop shortage exists, the loop names the node trade the family is
    furthest behind in (`farm:mining` / `farm:herbalism`), or `quest`.
    """
    kill = _kill_drop_short(plans)
    if kill is not None:
        return kill
    best: dict = {}
    for trades in (skills or {}).values():
        for trade in FARM_TRADES:
            value = int((trades or {}).get(trade) or 0)
            if value > 0:
                best[trade] = max(best.get(trade, 0), value)
    if not best:
        return (
            "quest",
            "nobody holds mining, herbalism or skinning, so the family roams",
        )
    trade = min(best, key=lambda t: (best[t], FARM_TRADES.index(t)))
    job = "farm:%s" % trade
    if not jobs.can_set(job):
        return "quest", (
            "%s is furthest behind (best %d), but the farm job is not wired "
            "here, so the family gathers by roaming" % (trade, best[trade])
        )
    return job, "%s is furthest behind (best %d)" % (trade, best[trade])


def phase_job(phase: str, facts: Facts) -> str:
    """The job a phase writes; '' for TOWN, whose errand writes its own."""
    if phase == GATHER:
        return facts.gather_job or "quest"
    if phase == CRAFT:
        return craft_rhythm.MODE_CRAFT
    if phase == TRAIN:
        return "train"
    return ""


def _held(phase: str, job: str, gather: str = "quest") -> bool:
    """Whether `job` on a member is what `phase` expects there.

    GATHER wants a farm job when the loop has one to name: a member left on
    `quest` is on the council and leveling drives, which walk to quest givers
    and never to a node, so it is not gathering."""
    job = str(job or "").strip().lower()
    if phase == GATHER:
        if job.startswith("farm:"):
            return True
        return job == "quest" and not str(gather or "").startswith("farm:")
    if phase == TOWN:
        return job in ("quest", jobs.TOWN_RUN)
    if phase == CRAFT:
        return job == craft_rhythm.MODE_CRAFT
    if phase == TRAIN:
        return job == "train"
    return False


def _joined(facts: Facts) -> str:
    """The phase a family joining the loop is already in, by its jobs."""
    held = {str(j or "").strip().lower() for j in facts.jobs.values()}
    if facts.errand_active or held == {jobs.TOWN_RUN}:
        return TOWN
    if held == {craft_rhythm.MODE_CRAFT}:
        return CRAFT
    if held == {"train"}:
        return TRAIN
    return GATHER


def _low_slots(facts: Facts) -> dict:
    """name -> free slots for each member below TOWN_FREE_SLOTS."""
    return {
        name: int(slots)
        for name, slots in sorted((facts.free_slots or {}).items())
        if slots is not None and int(slots) < TOWN_FREE_SLOTS
    }


def _low(facts: Facts, skip=()) -> list:
    """'Name (N)' for each member below TOWN_FREE_SLOTS free bag slots, except
    the members a town visit could not help (`skip`)."""
    return [
        "%s (%d)" % (name, slots)
        for name, slots in _low_slots(facts).items()
        if name not in skip
    ]


def _live_fruitless(state: State, facts: Facts) -> tuple:
    """The members still left out of the low-bag trigger: still below the bar,
    and not for longer than FRUITLESS_SECONDS."""
    if not state.fruitless:
        return ()
    low = _low_slots(facts)
    stamps = dict(state.fruitless_stamps)
    return tuple(
        name
        for name in state.fruitless
        if name in low and facts.now - stamps.get(name, 0.0) < FRUITLESS_SECONDS
    )


def _fruitless_after(state: State, facts: Facts) -> tuple:
    """(name, since when) for each member a town visit could not help, as the
    town phase ends now.

    NOT HELPED is still below the bar and either no roomier than when the phase
    began or still at the bag floor: a slot or two won on a visit of an hour
    sent the family straight back for the next one (#4485). A mark that still
    runs keeps its own time. One that has run out starts again, because this
    visit was the retry it allowed, and it failed too.
    """
    low = _low_slots(facts)
    marks = {
        name: facts.now
        for name, before in state.entered
        if name in low
        and (low[name] <= int(before) or low[name] <= bag_pressure.TOWN_RUN_FREE_SLOTS)
    }
    marks.update(
        (name, at)
        for name, at in state.fruitless_stamps
        if facts.now - at < FRUITLESS_SECONDS
    )
    return tuple(sorted(marks.items()))


def _due(facts: Facts) -> list:
    return sorted(name for name, due in (facts.train_due or {}).items() if due)


def _casting(facts: Facts) -> list:
    return sorted(n for n, c in (facts.casts or {}).items() if int(c or 0) > 0)


def _stocked_names(facts: Facts) -> list:
    """The crafters holding READY_CASTS casts. One is enough to sit down: an
    unfed crafter must not hold the others in gather for ever (#2501); its
    reagents are what the gathering and the next town visit are for."""
    return sorted(
        n for n, c in (facts.casts or {}).items() if int(c or 0) >= READY_CASTS
    )


def _bags_may_lag(facts: Facts) -> bool:
    """The errand fetched reagents, nobody shows a cast yet, and the bags have
    not had one refresh since it ended."""
    return (
        bool(facts.fetch)
        and not _casting(facts)
        and facts.errand_ended > 0
        and facts.now - facts.errand_ended < BAGS_REFRESH_SECONDS
    )


def _after_town(facts: Facts) -> tuple:
    casting = _casting(facts)
    if casting:
        return CRAFT, "%s can cast from the bags" % ", ".join(casting)
    due = _due(facts)
    if due:
        return TRAIN, "a rank or recipe is due for %s" % ", ".join(due)
    return GATHER, "nobody can cast and nothing is due at a trainer"


def _after_craft(facts: Facts) -> tuple:
    due = _due(facts)
    if due:
        return TRAIN, "a rank or recipe is due for %s" % ", ".join(due)
    return GATHER, "nothing is due at a trainer"


def _move(state: State, facts: Facts, to: str, why: str, ask_town: str = "") -> Step:
    """A phase change, its job and its one log line."""
    job = phase_job(to, facts)
    fruitless, stamps = state.fruitless, state.fruitless_stamps
    if state.phase == TOWN:
        stamps = _fruitless_after(state, facts)
        fruitless = tuple(name for name, _since in stamps)
    new = State(
        phase=to,
        since=facts.now,
        asserted=facts.now if job else 0.0,
        entered=tuple(sorted(_low_slots(facts).items())) if to == TOWN else (),
        fruitless=fruitless,
        fruitless_stamps=stamps,
    )
    line = "%s -> %s: %s" % (state.phase or "joined", to, why)
    if job:
        line += "; job %s" % job
    return Step(new, job=job, ask_town=ask_town, line=line, moved=True)


def _stay(state: State, facts: Facts) -> Step:
    """No phase change: set back a job another writer put on a member."""
    walk = facts.walk_due and state.phase == GATHER
    wrong = sorted(
        "%s=%s" % (name, job or "nothing")
        for name, job in (facts.jobs or {}).items()
        if (
            str(job or "").strip().lower() != "quest"
            if walk
            else not _held(state.phase, job, facts.gather_job)
        )
    )
    job = phase_job(state.phase, facts)
    if not wrong or not job or facts.now - state.asserted < REASSERT_SECONDS:
        return Step(state)
    return Step(
        replace(state, asserted=facts.now),
        job=job,
        line="%s holds: %s found on the job column; the loop owns it, so job %s"
        % (state.phase, ", ".join(wrong), job),
    )


def walk_first(facts: Facts) -> Facts:
    """The facts of a family whose walk to Lothos waits only for its job.

    GATHER can last GATHER_SECONDS, longer than the attunement step may hold the
    planner, so a family that began to farm in the minute its town errand ended
    never walked. Its gather job is `quest` until the walk is done, which is the
    job the walk starts from. TOWN, CRAFT and TRAIN are short and end first."""
    return replace(
        facts,
        walk_due=True,
        gather_job="quest",
        member_orders={},
        gather_why="the walk to Lothos Riftwaker comes first",
    )


def _town_ask(why: str) -> str:
    return LOOP_WHY + why


def _join(state: State, facts: Facts) -> Step:
    """A family seen for the first time joins at the phase its jobs say."""
    phase = _joined(facts)
    if phase == TOWN:
        return Step(
            State(phase=TOWN, since=facts.now, town_seen=facts.errand_active),
            line="joined -> town: the family is in town (%s)"
            % (facts.errand_why or "job town run"),
            moved=True,
        )
    step = _move(state, facts, phase, "joined the loop on its current job")
    if facts.jobs and all(
        str(j or "").strip().lower() == step.job for j in facts.jobs.values()
    ):
        step = replace(step, job="", state=replace(step.state, asserted=0.0))
    return step


def _gather(state: State, facts: Facts, elapsed: float) -> Step:
    live = _live_fruitless(state, facts)
    if live != state.fruitless:
        state = replace(
            state,
            fruitless=live,
            fruitless_stamps=tuple(
                (n, at) for n, at in state.fruitless_stamps if n in live
            ),
        )
    low = _low(facts, skip=live)
    if low:
        why = "%s below %d free bag slots" % (", ".join(low), TOWN_FREE_SLOTS)
        return _move(state, facts, TOWN, why, _town_ask(why))
    if elapsed >= GATHER_SECONDS:
        why = "%d hours gathered; the haul goes to the bank" % (GATHER_SECONDS // 3600)
        return _move(state, facts, TOWN, why, _town_ask(why))
    due = _due(facts)
    if due and elapsed >= GATHER_TRAIN_SECONDS:
        why = "a rank or recipe is due for %s" % ", ".join(due)
        return _move(state, facts, TRAIN, why)
    stocked = _stocked_names(facts)
    if elapsed < GATHER_MIN_SECONDS or not stocked:
        return _stay(state, facts)
    ready = "%s hold reagents for %d casts" % (", ".join(stocked), READY_CASTS)
    errands = sorted(set(facts.mail_waiting) | set(facts.fetch))
    if not errands:
        return _move(state, facts, CRAFT, ready)
    why = "%s, and %s have more in the mail or a bank" % (ready, ", ".join(errands))
    return _move(state, facts, TOWN, why, _town_ask(why))


def _town(state: State, facts: Facts, elapsed: float) -> Step:
    if facts.errand_active:
        return Step(replace(state, town_seen=True))
    if state.town_seen or facts.errand_ended >= state.since > 0:
        if _bags_may_lag(facts):
            # THE SAVED BAGS TRAIL THE WORLD: what the errand just bought or
            # took out of a bank is not in them yet. A craft phase started on
            # that guess ended within minutes with every crafter at zero casts
            # (#2501), so the loop waits one refresh and judges the bags.
            return Step(replace(state, town_seen=True))
        if (
            state.entered
            and facts.errand_ended > 0
            and facts.now - facts.errand_ended < BAGS_REFRESH_SECONDS
        ):
            # The same lag, for the bag count: a sale just made is not in the
            # saved bags yet, and judging now would call a visit that worked
            # fruitless.
            return Step(replace(state, town_seen=True))
        to, why = _after_town(facts)
        said = "the town errand ended; " + why
        report = crafters_line(facts.plans)
        if report:
            said += " (crafters: %s)" % report
        return _move(state, facts, to, said)
    if elapsed >= TOWN_START_SECONDS:
        to, why = _after_town(facts)
        late = "the town errand did not start in %d minutes; " % (
            TOWN_START_SECONDS // 60
        )
        return _move(state, facts, to, late + why)
    return Step(state, ask_town=_town_ask("the loop is in its town phase"))


def _craft_done(facts: Facts, elapsed: float) -> str:
    """Why the craft phase is over, or ''."""
    if elapsed >= CRAFT_MIN_SECONDS and not facts.casts:
        return "no crafter has a recipe whose reagents can be planned"
    if elapsed >= CRAFT_MIN_SECONDS and not _casting(facts):
        return "the reagents in the bags are spent"
    if elapsed >= CRAFT_SECONDS:
        return "%d minutes crafted" % (CRAFT_SECONDS // 60)
    return ""


def _craft(state: State, facts: Facts, elapsed: float) -> Step:
    done = _craft_done(facts, elapsed)
    if not done:
        return _stay(state, facts)
    to, why = _after_craft(facts)
    return _move(state, facts, to, "%s; %s" % (done, why))


def _train(state: State, facts: Facts, elapsed: float) -> Step:
    due = _due(facts)
    if not due:
        return _move(state, facts, GATHER, "nothing left to buy at a trainer")
    if elapsed >= TRAIN_SECONDS:
        why = "%d minutes at the trainers; %s still due, tried again next loop" % (
            TRAIN_SECONDS // 60,
            ", ".join(due),
        )
        return _move(state, facts, GATHER, why)
    return _stay(state, facts)


_PHASE_STEP = {GATHER: _gather, TOWN: _town, CRAFT: _craft, TRAIN: _train}


def decide(state: State, facts: Facts) -> Step:
    """The loop's next step for one family (or, later, one member)."""
    if facts.in_run:
        # A run opened: the slice did its work, and the next one starts after it.
        return Step(
            replace(state, queued_since=0.0, yielded=False),
            line="waits: a dungeon run is under way",
        )
    if facts.trade_turn:
        # The recovered turn owns its whole bounded window. The loop may
        # still gather, craft and train, then a fresh queued slice starts.
        state = replace(state, queued_since=0.0, yielded=False)
    if not facts.run_queued:
        if state.queued_since or state.yielded:
            state = replace(state, queued_since=0.0, yielded=False)
    elif state.yielded:
        return Step(state)  # said once; the dungeon job stands
    if facts.queue_owns:
        return Step(state, line="waits: the campaign queue owns the job")
    if facts.run_queued and not facts.trade_turn:
        started = state.queued_since or facts.now
        held = facts.now - started
        if held >= QUEUED_SLICE_SECONDS:
            return Step(
                replace(state, queued_since=started, yielded=True),
                line="yields: a campaign run is queued and the loop has held "
                "the family %d minutes (the slice is %d); the dungeon job "
                "stands until the run opens or the queue's stall breaker "
                "fires" % (held // 60, QUEUED_SLICE_SECONDS // 60),
                yielded=True,
            )
        state = replace(state, queued_since=started)
    step = _decide_phase(state, facts)
    if facts.run_queued and not step.state.queued_since:
        step = replace(step, state=replace(step.state, queued_since=state.queued_since))
    return step


def _decide_phase(state: State, facts: Facts) -> Step:
    if not state.phase:
        return _join(state, facts)
    if facts.errand_active and state.phase != TOWN:
        return Step(
            replace(
                state,
                phase=TOWN,
                since=facts.now,
                asserted=0.0,
                town_seen=True,
                entered=tuple(sorted(_low_slots(facts).items())),
            ),
            line="%s -> town: the town errand started on its own (%s)"
            % (state.phase, facts.errand_why or "no reason given"),
            moved=True,
        )
    step = _PHASE_STEP.get(state.phase)
    if step is None:
        return _move(state, facts, GATHER, "unknown phase %r" % state.phase)
    return step(state, facts, facts.now - state.since)


def queued_targets(targets: dict, reachable) -> dict:
    """The gather targets while a run is queued: a farm job whose field is out
    of reach of the run's door (`reachable(job)` is False) becomes the roaming
    fallback, so no member is sent where the family cannot regroup from. A job
    that is not a farm job is left as it is."""
    out = {}
    for name, job in (targets or {}).items():
        farm = bool(job) and jobs.is_farm_job(job)
        out[name] = QUEUED_FALLBACK if farm and not reachable(job) else job
    return out


def line(family: str, step: Step) -> str:
    """One plain log line naming the family, or '' when there is nothing new."""
    if not step.line:
        return ""
    return "profession loop: %s: %s" % (family, step.line)
