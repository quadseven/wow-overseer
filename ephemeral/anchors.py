"""data/decrees/anchors.yaml: the ONE place literal coordinates may live.

Every entry is a position a real character stood at, with its provenance. A
guessed z has no navmesh and has already killed a character, so a decree never
carries a coordinate: it names an anchor. An entry whose position has not yet
been copied from its source is `pending: true`; lint warns when a decree uses
one and the seed compiler refuses it.
"""

import pathlib
import re

from .miniyaml import loads

DEFAULT_PATH = (
    pathlib.Path(__file__).resolve().parent.parent / "data" / "decrees" / "anchors.yaml"
)
FILE_NAME = DEFAULT_PATH.name
_KEY = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
_NUM = (int, float)
_PROVENANCE = ("source", "ref", "observed")


def path_for(decree_path):
    """The anchors.yaml a decree is read with: the one beside it, else this tree's.

    A runner sends the default branch's file along with the decree, so that a
    world whose image is older still knows an anchor added since."""
    beside = pathlib.Path(decree_path).with_name(FILE_NAME)
    return beside if beside.is_file() else DEFAULT_PATH


class Anchors:
    def __init__(self, entries):
        self.entries = entries

    @classmethod
    def load(cls, path=None):
        path = pathlib.Path(path or DEFAULT_PATH)
        doc = loads(path.read_text(encoding="utf-8"))
        return cls((doc or {}).get("anchors") or {})

    def has(self, key):
        return key in self.entries

    def is_pending(self, key):
        return bool(self.entries.get(key, {}).get("pending"))

    def position(self, key):
        """(map, zone, x, y, z, o) of a captured anchor, or None when pending."""
        e = self.entries[key]
        if e.get("pending"):
            return None
        return (e["map"], e.get("zone", 0), e["x"], e["y"], e["z"], e["o"])


def validate(doc):
    """Problems with an anchors document, as a list of strings."""
    if not isinstance(doc, dict) or set(doc) != {"anchors"}:
        return ["anchors.yaml must hold exactly one top-level key: anchors"]
    entries = doc["anchors"] or {}
    if not isinstance(entries, dict):
        return ["anchors must be a mapping"]
    problems = []
    for key, e in entries.items():
        where = f"anchors.{key}"
        if not _KEY.match(str(key)):
            problems.append(f"{where}: key must be kebab-case")
        if not isinstance(e, dict):
            problems.append(f"{where}: must be a mapping")
        elif e.get("pending") is True:
            problems.extend(_pending_problems(where, e))
        else:
            problems.extend(_captured_problems(where, e))
    return problems


def _pending_problems(where, e):
    problems = []
    extra = set(e) - {"pending", "todo"}
    if extra:
        problems.append(
            f"{where}: a pending anchor holds no position ({sorted(extra)})"
        )
    if not e.get("todo"):
        problems.append(
            f"{where}: a pending anchor needs `todo` naming the source row to copy"
        )
    return problems


def _captured_problems(where, e):
    problems = [
        f"{where}: unknown field {k!r}"
        for k in sorted(set(e) - {"map", "zone", "x", "y", "z", "o", "provenance"})
    ]
    for k in ("map", "x", "y", "z", "o"):
        if not isinstance(e.get(k), _NUM) or isinstance(e.get(k), bool):
            problems.append(f"{where}: {k} must be a number")
    prov = e.get("provenance")
    if not isinstance(prov, dict):
        problems.append(
            f"{where}: provenance is required (where a real character stood)"
        )
        return problems
    problems += [
        f"{where}: provenance.{k} is required" for k in _PROVENANCE if not prov.get(k)
    ]
    problems += [
        f"{where}: unknown provenance field {k!r}"
        for k in sorted(set(prov) - set(_PROVENANCE) - {"note"})
    ]
    return problems
