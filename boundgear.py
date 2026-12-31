"""Which bound gear a member with full bags may sell (#1592).

The counter rule (vendorsale.py) and the guild loot policy (lootpolicy.py) both
let a bound green or blue piece go when its holder will never wear it. Neither
knows fire resistance, an item set or the holder's other specs, so `kept` names
the pieces that stay although both would sell them:

  * a piece with fire resistance, on the template or by its suffix
  * a piece of an item set
  * the best piece of a slot for another spec of the holder's class, when that
    spec would put it on over what the holder wears
  * a blue piece that is not below the worn one by the holder's own spec
  * a piece with any of these facts unread

PURE. Rows in, reasons out. The bridge reads the rows.
"""

from __future__ import annotations

import dataclasses

import armory
import equipscore
import gearscore
import guildrun

UNCOMMON, RARE = 2, 3
_SOULBOUND = 1
_EQUIPMENT = frozenset({equipscore.ITEM_CLASS_WEAPON, equipscore.ITEM_CLASS_ARMOR})
UNREAD = "%s could not be read"


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def candidate(bound, item_class, quality, sell_price) -> bool:
    """A priced, bound, green or blue weapon or armor piece."""
    return (
        bool(bound)
        and _int(item_class) in _EQUIPMENT
        and _int(quality) in (UNCOMMON, RARE)
        and (_int(sell_price) or 0) > 0
    )


def _suffix_hold(row: dict, book) -> str:
    if not _int(row.get("random_property_id")):
        return ""
    name = armory._random_property(row, book)[0] if book is not None else ""
    if not name:
        return UNREAD % "its suffix"
    return "its suffix names fire" if "fire" in name.lower() else ""


def _fact_hold(fact: dict, row, book) -> str:
    """Why the piece stays, by what it is; '' when that does not hold it."""
    bound = (_int(fact.get("instance_flags")) or 0) & _SOULBOUND
    if not candidate(
        bound, fact.get("item_class"), fact.get("quality"), fact.get("sell_price")
    ):
        return "not a priced bound green or blue piece"
    fire, itemset = _int(fact.get("fire_res")), _int(fact.get("itemset"))
    if fire is None or itemset is None or row is None:
        return UNREAD % "its facts"
    return _kind_hold(max(fire, _int(row.get("fire_res")) or 0), itemset, row, book)


def _kind_hold(fire: int, itemset: int, row: dict, book) -> str:
    """Why a piece of this kind stays whatever its holder's own spec says."""
    if fire > 0:
        return "it has fire resistance"
    if itemset:
        return "it is a set piece"
    return _suffix_hold(row, book)


def special(row: dict, book=None) -> bool:
    """Fire gear, a set piece, or a piece whose facts say neither yes nor no: it
    is kept for more than the spec it is scored by."""
    fire, itemset = _int(row.get("fire_res")), _int(row.get("itemset"))
    if fire is None or itemset is None:
        return True
    return bool(_kind_hold(fire, itemset, row, book))


def other_specs(wearer) -> tuple:
    """The holder as each other spec of its class."""
    prefix = gearscore.class_prefix(guildrun.raidroles_class_name(wearer.class_id))
    return tuple(
        dataclasses.replace(
            wearer,
            spec=spec,
            role=str(gearscore.load_spec(spec).get("role") or ""),
            shield_tank=spec in equipscore.SHIELD_TANK_SPECS,
        )
        for spec in gearscore.spec_ids()
        if spec.startswith(prefix) and spec != wearer.spec
    )


def second_use(row: dict, wearer, gear_rows, book=None) -> str:
    """Why the holder still wants a piece its own spec does not (#2381): fire
    resistance, an item set, or the best of what it carries for another spec of
    its class. '' when nothing does. An unread fact holds the piece.

    `row` is one of the holder's scored rows, `gear_rows` are all of them."""
    fire, itemset = _int(row.get("fire_res")), _int(row.get("itemset"))
    if fire is None or itemset is None:
        return UNREAD % "its facts"
    why = _kind_hold(fire, itemset, row, book)
    if why:
        return why
    if wearer is None or not wearer.spec:
        return UNREAD % "its holder's spec"
    guid = _int(row.get("item_guid"))
    worn = [r for r in gear_rows if r.get("equipment_slot") is not None]
    carried = [r for r in gear_rows if r.get("equipment_slot") is None]
    for spec in other_specs(wearer):
        if any(
            int(p.guid) == guid for p in equipscore.choose(spec, worn, carried, book)
        ):
            return "the best for its holder as %s" % spec.spec
    return ""


def _below(new: tuple, old: tuple) -> bool:
    """Is `new` worth less than `old`, by the score `equipscore.beats` reads?"""
    index = 0 if equipscore._spec_decides(new, old) else 1
    return old[index] - new[index] > equipscore.EPSILON


def _rivals(row: dict, worn) -> list:
    """The worn pieces `row` would take the place of."""
    kind = _int(row.get("inventory_type")) or 0
    if kind in equipscore.HAND_TYPES:
        slots = {equipscore.MAIN_HAND_SLOT, equipscore.OFF_HAND_SLOT}
    else:
        group = equipscore.SINGLE.get(kind) or equipscore.PAIRS.get(kind)
        slots = {s for s, name in equipscore.WORN_GROUP.items() if name == group}
    return [w for w in worn if _int(w.get("equipment_slot")) in slots]


def newer_than_worn(row: dict, worn) -> bool:
    """Is `row` of a higher item level than a worn piece it would take the place
    of, or is there none? An unread level counts as higher."""
    level = _int(row.get("item_level"))
    rivals = [_int(w.get("item_level")) for w in _rivals(row, worn)]
    if level is None or None in rivals:
        return True
    return not rivals or level > min(rivals)


def _blue_hold(row: dict, wearer, worn, book) -> str:
    if equipscore.waits_on_skill(row, wearer):
        return "the holder can still learn its weapon skill"
    if equipscore.refusal(row, wearer):
        return ""  # its class or armor type never wears it
    rivals = _rivals(row, worn)
    pair = _int(row.get("inventory_type")) in equipscore.PAIRS
    if len(rivals) < (2 if pair else 1):
        return "nothing worn to judge the blue piece against"

    def worth(piece):
        key = equipscore._KEY.get(_int(piece.get("inventory_type")), "")
        return equipscore.value(piece, wearer, key, book)

    if all(_below(worth(row), worth(rival)) for rival in rivals):
        return ""
    return "a blue piece not below the worn one"


def kept(facts, wearer, gear_rows, book=None) -> dict:
    """item guid -> why the piece stays, for one holder's bound pieces.

    `facts` are the loot policy's rows for the pieces; `gear_rows` are the
    holder's scored rows, worn and carried. A piece left out may go.
    """
    row_of = {_int(r.get("item_guid")): r for r in gear_rows}
    worn = [r for r in gear_rows if r.get("equipment_slot") is not None]
    out: dict = {}
    judged = []
    for fact in facts:
        guid = _int(fact.get("item_guid"))
        row = row_of.get(guid)
        why = _fact_hold(fact, row, book)
        if not why and (wearer is None or not wearer.spec):
            why = UNREAD % "its holder's spec"
        if why:
            out[guid] = why
        else:
            judged.append(row)
    if not judged:
        return out
    for spec in other_specs(wearer):
        for pick in equipscore.choose(spec, worn, judged, book):
            out.setdefault(int(pick.guid), "the best for its holder as %s" % spec.spec)
    for row in judged:
        guid = _int(row.get("item_guid"))
        if guid not in out and _int(row.get("quality")) == RARE:
            why = _blue_hold(row, wearer, worn, book)
            if why:
                out[guid] = why
    return out
