"""HTTP adapter for the live map: serves the page and /api/map JSON.

Thin by design (the tracker-f9005601 seam rule): MySQL rows in, build_payload
out, bytes over HTTP. No logic here that tests would want to reach.
"""
from __future__ import annotations

import collections
import contextlib
import functools
import gzip
import hashlib
import hmac
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from typing import NamedTuple
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

import pymysql

import achievements
import apiv2
import apiv3
from apiv2 import members as v2_members
from apiv2 import operator as v2_operator
from apiv2 import presence as v2_presence
from apiv2 import run as v2_run
from apiv2._context import Context as _V2Context
import agenda
import appbuild
import deployinfo
import armory
import gearupgrades
import bag_pressure
import bankpolicy
import basepath
import campaignplan
import campaignqueue
import chat
import classreagents
import clientstate
import clipcutter
import clipledger
import clipserve
import council
import craft_rhythm
import crossing
import decree
import talkorder
import priorities
import director
import dungeonplan
import eventclips
import eye
import families
import family
import frames
import goals
import guildbank
import guildcraft
import places
import guildgear
import guildroute
import gearrouting
import gearroutingexec
import gearroutingread
import seatmeter
import jev_openai
import jevview
import levelroute
import llmmode
import meter
import lootcouncil
import gearorigin
import lootstory
import modelviewer
import needs
import partystatus
import partyvoice
import questlog
import raidgoals
import holdings
import itemsource
import guildfacts
import guildrun
import nowstatus
import raidgear
import raidroles
import preraid
import preraidcatalog
import raidready
import raidsupply
import readcache
import recap
import runreport
import realm
import realmread
import restartnotice
import restsupply
import runtimeline
import stream
import tradespec
import voice
import vclient
import watchwall
import wealth
from map_core import build_payload
from transform import Geometry

log = logging.getLogger("wow-map")

HERE = os.path.dirname(os.path.abspath(__file__))
GEO = Geometry.load(HERE)
ZONE_NAMES = recap.zone_names(GEO.continents)
# The frozen client talent tables, read once at import exactly as GEO is.
# `character_talent` stores nothing but spell ids, and acore_world's own
# talent_dbc and talenttab_dbc are EMPTY tables, so this committed file is
# the only thing that can turn a learned spell back into "2/3 Improved
# Renew". Built by tools/gen_talents.py; see armory.py for why it is a
# file rather than a mount or a database load.
BOOK = armory.TalentBook.load(HERE)
# And the item tables, for the same reason: icons, spell text, sets and the
# random-suffix tables are client data, frozen by tools/gen_items.py.
ITEMS = armory.ItemBook.load(HERE)
# And the craft tables, third of the frozen books: every ability on every
# profession's skill line, which is the DENOMINATOR of the Trades view's
# completion figure. Same reason as the other two - skilllineability_dbc is
# empty on this realm - and the same read-once-at-import shape. Built by
# tools/craftbook_from_dbc.py.
CRAFTBOOK = tradespec.load_craftbook(HERE)
ITEM_COSTS = itemsource.load_costs(HERE)
PORT = int(os.environ.get("PORT", "8080"))
# THE READ-ONLY LISTENER. Same process, same GET table, and no write route at
# all (ReadOnlyHandler). It exists for callers that may read the realm but
# must never steer it: an agent pod that runs a third-party model can be
# talked into a POST, and the main port has no auth by design (see the note
# above _FRAMES). A network policy admits such callers to this port only.
READONLY_PORT = int(os.environ.get("READONLY_PORT", "8081"))
# Both listeners bind every interface: in a pod the only interface outside
# loopback is the pod network, and the Service and network policies decide
# who reaches each port.
LISTEN_HOST = "0.0.0.0"  # noqa: S104 - pod network; access is set by policy
# WHERE THIS COPY IS MOUNTED. "" at the root, "/dev" under a path. Read
# once at import exactly as PORT is, and deliberately allowed to raise:
# basepath.py says why a value that was SET and cannot be read must stop
# the process rather than quietly become the root. The ingress strips the
# prefix before proxying, so nothing below this line ever reads it - the
# only thing it changes is the URLs the page emits.
BASE_PATH = basepath.mount_from_environment(os.environ)

# The model-viewer cache (modelviewer.py): an emptyDir on the pod, a temp
# directory locally, capped in bytes either way. The fetcher is the one
# outbound call this server makes to the internet, and it is made only for
# a path modelviewer.classify has admitted.
MODEL_CACHE = modelviewer.DiskCache(
    modelviewer.default_cache_dir(),
    int(os.environ.get("MODEL_CACHE_MB", "512")) * 1024 * 1024,
)

# Aura sampling is deliberately separate from /api/family and /api/wall.
# Those endpoints are polled frequently and read cheap snapshot rows; this one
# asks each live character through the worldserver command queue. Its short
# window is a row of ROUTE_META, so overlapping page polls share one sample.
AURA_PROBE_TIMEOUT_SECONDS = 3.0

# This is only the local, committed talent reference. It names the small set of
# aura spell ids that are talent ranks; every other spell stays an id. The
# item spell text table contains descriptions, not names, and is not used here.
_AURA_SPELL_NAMES = {
    spell: (talent["name"], rank)
    for spell, (talent, rank) in BOOK.by_spell.items()
}

# These party buffs are ordinary spell ranks, not talent ranks, so the talent
# reference above cannot name them. Keep the known family-support spells
# readable while unknown auras continue to expose their spell ID.
_AURA_SUPPORT_SPELL_NAMES = {
    976: "Shadow Protection",
    1126: "Mark of the Wild",
    1243: "Power Word: Fortitude",
    1244: "Power Word: Fortitude",
    1245: "Power Word: Fortitude",
    1460: "Arcane Intellect",
    1461: "Arcane Intellect",
    14752: "Divine Spirit",
}


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, msg, headers, fp)


_UPSTREAM_OPENER = urllib.request.build_opener(_NoRedirectHandler)


def _fetch_upstream(url: str) -> tuple[int, bytes]:
    # S310: `url` is modelviewer.UPSTREAM plus an allowlisted, charset-checked
    # path - never anything the request wrote - so no scheme other than
    # https can reach here.
    req = urllib.request.Request(  # noqa: S310
        url, headers={"User-Agent": modelviewer.USER_AGENT})
    try:
        with _UPSTREAM_OPENER.open(
                req, timeout=modelviewer.UPSTREAM_TIMEOUT_SECONDS) as resp:
            raw_length = resp.headers.get("Content-Length")
            if raw_length is not None:
                try:
                    content_length = int(raw_length)
                except ValueError:
                    content_length = -1
                if content_length > modelviewer.MAX_ASSET_BYTES:
                    raise ValueError("upstream model asset exceeds size limit")
            body = resp.read(modelviewer.MAX_ASSET_BYTES + 1)
            if len(body) > modelviewer.MAX_ASSET_BYTES:
                raise ValueError("upstream model asset exceeds size limit")
            return resp.status, body
    except urllib.error.HTTPError as e:
        code = e.code
        e.close()
        return code, b""


MODELS = modelviewer.Store(MODEL_CACHE, _fetch_upstream)

# WoW's own name rule (same as the bridge); anything else never reaches SQL.
_NAME_RE = re.compile(r"^[A-Za-z]{2,12}$")


# A row id or map id as the query string spells it: ASCII digits only.
# str.isdigit alone admits superscripts and other Unicode digits that
# int() then refuses, which turned a bad cursor into a 503 and a logged
# traceback instead of the 400 it is.
def _row_id(raw: str) -> bool:
    return raw.isascii() and raw.isdigit() and len(raw) <= 18

# The inner voice, reached exactly as the bridge reaches it. Duplicated
# rather than imported because bridge.py is the Discord process (importing
# it would pull in discord.py and its env contract); the defaults, the
# thinking-disabled body and the generous budget below must stay in step
# with bridge._ask_llm, which is why they are named identically.
LLM_URL = os.environ.get(
    "LLM_URL", "https://llm-service.example.com"
)
LLM_MODEL = os.environ.get("LLM_MODEL", "spark:warm-any")
LLM_TIMEOUT = float(os.environ.get("LLM_TIMEOUT_SECONDS", "120"))

# A chat POST is a name plus a sentence; anything larger is not a request
# this page makes, and an unbounded read would be a memory hole.
MAX_BODY = 4096

# THE OPERATOR SWITCH IS THE SERVER'S, NOT ONLY THE APP'S (#1842). These
# three routes queue orders the whole family obeys, start a game client, or
# hold a request thread on the model gateway. The app already draws them
# locked unless GET /api/v2/operator says OVERSEER_OPERATOR_ACTIONS is on, but
# a post from anywhere on the network used to be obeyed regardless. Off (the
# default, and what the deployment sets today), each answers 403 and does
# nothing; on, the network-only trust model stands. /api/director keeps its
# own token, /api/spectate is the dashboard's Watch order (a run id only), and
# /api/frame is the capture agent's.
OPERATOR_ROUTES = frozenset({"/api/chat", "/api/decree", "/api/watch", "/api/spectate"})

# AT MOST THIS MANY /api/chat MODEL CALLS AT ONCE (#1842). Each one holds a
# request thread on the gateway for up to LLM_TIMEOUT, and ThreadingHTTPServer
# caps nothing, so past this the post is told to come back (429) instead of
# opening another connection and writing another row.
CHAT_MAX_CALLS = 2
_CHAT_CALLS = threading.BoundedSemaphore(CHAT_MAX_CALLS)

# The operator's key for POST /api/director. Unset, the Watcher cannot be
# ordered over HTTP at all (the Discord door has its own allow-list of users).
_DIRECTOR_TOKEN = os.environ.get("OVERSEER_DIRECTOR_TOKEN", "").strip()

# The shared secret the clip cutter sends as a bearer header on the pending read
# and the three cutter POSTs. Unset, those four routes refuse (503): they fail
# closed. The value comes from the deployment's secret store, never the repo.
CUTTER_TOKEN = os.environ.get("CUTTER_TOKEN", "").strip()

# Optional bearer secret for POST /api/frame. Unset, the route relies on the
# non-simple Content-Type check and the private network; set, every frame POST
# must carry Authorization: Bearer <token> (compared in constant time).
_FRAME_TOKEN = os.environ.get("OVERSEER_FRAME_TOKEN", "").strip()

# What the inner voice is told the character IS. panel.py has its own copy
# for the panel's own labels; importing it here would couple the prompt's
# wording to the panel's rendering choices.
_MAP_RACE_NAMES = {1: "Human", 2: "Orc", 3: "Dwarf", 4: "Night Elf", 5: "Undead",
                   6: "Tauren", 7: "Gnome", 8: "Troll", 10: "Blood Elf", 11: "Draenei"}
MAP_CLASS_NAMES = {1: "Warrior", 2: "Paladin", 3: "Hunter", 4: "Rogue", 5: "Priest",
                    6: "Death Knight", 7: "Shaman", 8: "Mage", 9: "Warlock", 11: "Druid"}

# One short-lived connection per poll, same posture as the bridge; the map
# refresh cadence (5s, one client or two) makes pooling pure complexity.
def _connect() -> pymysql.connections.Connection:
    return pymysql.connect(
        host=os.environ.get("MYSQL_HOST", "mysql"),
        user="root",
        password=os.environ["MYSQL_ROOT_PASSWORD"],
        database="acore_characters",
        autocommit=True,
        cursorclass=pymysql.cursors.DictCursor,
        # Bounded, always: ThreadingHTTPServer spawns a thread per request
        # and the page polls every 5s whether or not the last poll returned.
        # PyMySQL's default read/write timeout is INFINITE, so a hung MySQL
        # would accumulate stuck threads (each pinning a connection) without
        # bound. With these, a hang becomes a 503 within seconds.
        connect_timeout=5,
        read_timeout=10,
        write_timeout=10,
    )


_DECREE_DB_LOCK = "wow_map_decree"
_SPECTATE_RECOVER_DB_LOCK = "wow_map_spectate_recover"
_STREAM_SWEEP_DB_LOCK = "wow_map_stream_sweep"
_CLIP_SCAN_DB_LOCK = "wow_map_clip_scan"
# Strictly below _connect()'s read_timeout (10 s) so MySQL returns 0 cleanly
# before the socket read timeout fires; a wait that cannot acquire the lock
# within 8 s refuses the request with 503 rather than running unlocked.
_DB_LOCK_TIMEOUT_SECONDS = 8


class LockNotAcquiredError(RuntimeError):
    """A MySQL advisory lock was not acquired within its timeout."""


@contextlib.contextmanager
def _mysql_lock(name: str, timeout: int = _DB_LOCK_TIMEOUT_SECONDS, connect=None):
    """Hold a MySQL GET_LOCK on one dedicated connection for the block.

    The connection stays open across the entire critical section because MySQL
    ties an advisory lock to the session that acquired it. If GET_LOCK does not
    return 1 (0 on timeout, None on error), the connection is closed without
    RELEASE_LOCK and LockNotAcquiredError is raised so the caller never runs
    unlocked.
    """
    conn = (connect or _connect)()
    acquired = False
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT GET_LOCK(%s, %s) AS acquired", (name, timeout))
            row = cur.fetchone()
        val = (
            row.get("acquired")
            if isinstance(row, dict)
            else (row[0] if row else None)
        )
        if val != 1:
            if val is None:
                log.warning(
                    "MySQL GET_LOCK(%r, %s) returned NULL (server error)",
                    name,
                    timeout,
                )
            raise LockNotAcquiredError(
                f"could not acquire MySQL lock {name!r} within {timeout}s (got {val!r})"
            )
        acquired = True
        yield
    finally:
        try:
            if acquired:
                with conn.cursor() as cur:
                    cur.execute("SELECT RELEASE_LOCK(%s)", (name,))
        except Exception:
            log.exception("failed to release MySQL lock %r", name)
        finally:
            conn.close()


# WHO THE FAMILIES ARE, their guilds, and who a read may answer about
# (families.py). Read at most once per GET: do_GET opens FAMILIES.request()
# around every handler. The lambda keeps _connect late-bound.
FAMILIES = families.Families(families.SqlStore(lambda: _connect()), family.roster)


def _realm_families() -> dict:
    """/api/realm's `families` and `guilds`: the app's nav, routes and guild
    pages are drawn from these rather than from names written into it.

    Read apart from the realm banner, and ANY failure here is null in both
    fields, logged, rather than a failed banner: which world this is, and
    whether it is production, does not depend on who is in it.
    """
    try:
        return {
            "families": [{"key": k, "names": v} for k, v in FAMILIES.families().items()],
            "guilds": FAMILIES.guilds(),
        }
    except Exception:  # noqa: BLE001 - the banner must stand; logged below
        log.exception("realm: the families read failed; the app draws no family")
        return {"families": None, "guilds": None}


def _bridge_started() -> float | None:
    """When the bridge process began, from the row it renews (deployinfo.py).

    None when no fresh row stands or the read fails, logged: the banner does
    not depend on the bridge, and only the uptime goes unknown.
    """
    try:
        with realmread.Session(_connect) as rd:
            rows = rd.rows(deployinfo.BRIDGE_READ_SQL,
                           (deployinfo.MEMO_KIND, deployinfo.MEMO_SUBJECT),
                           what="overseer_bridge_memo")
    except Exception:  # noqa: BLE001 - the banner must stand; logged below
        log.exception("realm: the bridge start read failed; uptime goes unknown")
        return None
    return float(rows[0]["since"]) if rows else None


# --- which realm this is (tracker-996c0da9) ------------------------
#
# FIRST AMONG THE FETCHES ON PURPOSE, and the handler is likewise first among
# the routes. Every other read on this page answers a question about the world;
# this one answers which world, and that is the question the rest of the page's
# answers are only meaningful inside of. It also keeps this code out of the
# windows that seven other suites slice map_server.py by, none of which start
# above _fetch_rows.
#
# WHY THIS READS THREE PLACES AND NOT ONE. The realms are deliberately not
# rolled together, so on any given day they are running different builds of the
# module, and the newest table is absent on the oldest realm. The banner has to
# be at its most useful exactly there:
#
#   overseer_build       everything, when the realm's worldserver is new enough
#                        to have it. The only source that knows the realm kind.
#   acore_world.version  AzerothCore writing down its own revision at startup,
#                        with no module involved. Present on every realm that
#                        has ever started, which is what lets this banner name
#                        the core before a single worldserver has been rolled.
#   acore_auth.realmlist the realm's client-facing name, for the same reason.
#
# EVERY ONE OF THE THREE IS GUARDED, INCLUDING THE TWO CORE TABLES that nothing
# else on this page bothers to guard. That is not consistency for its own sake.
# The rule elsewhere is that a core table is always there and a module table may
# not be, and the rule is right - but it is a rule about tables, and this is the
# one banner on the site whose whole job is to be trustworthy when something is
# wrong. A page that renders "REALM NOT VERIFIED" is doing its job; a page that
# 500s has told the reader nothing at all about what they are looking at.
BUILD_SQL = "SELECT name, value, source, reported_at FROM overseer_build"
WORLD_VERSION_SQL = "SELECT core_version FROM acore_world.version LIMIT 1"
REALMLIST_SQL = "SELECT name FROM acore_auth.realmlist ORDER BY id LIMIT 1"


_CROSSING_SQL = "SELECT value FROM overseer_build WHERE name = 'crossing'"


def _note_module_crossing() -> None:
    """Tell crossing.py what the running module says it can cross (#671).

    The bridge process reads this build fact every queue pass, but this is a
    separate process with its own copy of crossing.py, so without this read
    the console judged every door on the other continent "no way across yet"
    while the module reported `crossing = boards`. A realm whose worldserver
    predates the row reads as before: no crossing.
    """
    try:
        with realmread.Session(_connect) as rd:
            rows = rd.rows(_CROSSING_SQL, what="overseer_build crossing")
    except Exception:
        # A failed read must never block an order: the console keeps whatever
        # crossing fact it last read, which is what it did before this read.
        log.exception("decree: could not read the module's crossing fact")
        return
    value = ""
    if rows:
        row = rows[0]
        value = row.get("value") if isinstance(row, dict) else row[0]
    crossing.note_module_crossing(value or "")


def _fetch_realm() -> dict:
    """Everything the realm banner reads, in one connection.

    No parameters and no user input anywhere in it: this endpoint answers a
    question about the deployment, not about anybody the caller can name.
    """
    with realmread.Session(_connect) as rd:
        build_rows = rd.rows(BUILD_SQL, what="overseer_build")
        version_rows = rd.rows(WORLD_VERSION_SQL,
                               what="acore_world.version")
        realmlist_rows = rd.rows(REALMLIST_SQL,
                                 what="acore_auth.realmlist")
        db_now = rd.db_now()
    return {"build_rows": build_rows, "version_rows": version_rows,
            "realmlist_rows": realmlist_rows, "now": db_now}


def _fetch_rows() -> list[dict]:
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT name, level, race, map_id, pos_x, pos_y, in_combat, is_bot, "
                "TIMESTAMPDIFF(SECOND, updated_at, NOW()) AS age_seconds "
                # Same 60s freshness rule as the bridge - the module sweeps
                # logged-out rows on this cadence, and the two readers of the
                # snapshot must not disagree about who is online.
                "FROM overseer_snapshot WHERE updated_at > NOW() - INTERVAL 60 SECOND"
            )
            return list(cur.fetchall())
    finally:
        conn.close()


def _aura_name(spell: int) -> str | None:
    """Name known support spells and talent ranks from committed references."""
    support_name = _AURA_SUPPORT_SPELL_NAMES.get(spell)
    if support_name is not None:
        return support_name
    found = _AURA_SPELL_NAMES.get(spell)
    if found is None:
        return None
    name, rank = found
    return f"{name} (Rank {rank})"


def _normalize_auras(result) -> list[dict]:
    """Validate a live probe result and retain unknown spells by id."""
    if isinstance(result, dict):
        result = result.get("auras")
    if not isinstance(result, list):
        raise ValueError("probe result has no aura list")
    auras = []
    for aura in result:
        if not isinstance(aura, dict):
            raise ValueError("probe returned a malformed aura")
        try:
            spell = int(aura["spell"])
            stacks = int(aura.get("stacks", 1))
            remaining_ms = int(aura.get("remaining_ms", 0))
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("probe returned an aura without valid numeric fields") from exc
        positive = aura.get("positive")
        if not isinstance(positive, bool):
            raise ValueError("probe returned an aura without polarity")
        caster = aura.get("caster")
        item = {
            "spell": spell,
            "stacks": max(0, stacks),
            # The worldserver uses -1 for permanent auras. Preserve that
            # sentinel; turning it into zero would claim the aura just expired.
            "remaining_ms": remaining_ms,
            "positive": positive,
            "caster": caster,
        }
        name = _aura_name(spell)
        if name is not None:
            item["name"] = name
        auras.append(item)
    return auras


def _aura_probe_result(row: dict) -> dict:
    """Translate one completed probe command into the API member state."""
    if row["status"] == "delivered" and row["result"]:
        try:
            parsed = json.loads(row["result"])
            return {"status": "online", "auras": _normalize_auras(parsed)}
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            return {"status": "error", "error": str(exc), "auras": []}

    detail = str(row["detail"] or row["status"])
    offline = any(word in detail.lower() for word in ("offline", "not online", "not found"))
    return {
        "status": "offline" if offline else "error",
        "error": detail,
        "auras": [],
    }


def _queue_aura_probes(cur, targets: list[tuple[str, str]]) -> dict:
    pending = {}
    for family_name, name in targets:
        cur.execute(
            "INSERT INTO overseer_command "
            "(target_name, command, kind, source) "
            "VALUES (%s, 'auras', 'probe', 'api:auras')",
            (name,),
        )
        pending[cur.lastrowid] = (family_name, name)
    return pending


def _read_aura_probes(cur, pending: dict, responses: dict) -> None:
    if not pending:
        return
    marks = ",".join(["%s"] * len(pending))
    query = (
        "SELECT id, status, detail, result FROM overseer_command "
        f"WHERE id IN ({marks})"  # noqa: S608 - markers contain no user input
    )
    cur.execute(query, tuple(pending))
    for row in cur.fetchall():
        if row["status"] in ("pending", "claimed", "verifying"):
            continue
        family_name, name = pending.pop(row["id"])
        responses[(family_name, name)] = _aura_probe_result(row)


def _sample_auras(rosters: dict, timeout: float = AURA_PROBE_TIMEOUT_SECONDS) -> dict:
    """Ask fixed roster members through overseer_command and read the results."""
    targets = [(family_name, name) for family_name, names in rosters.items()
               for name in names]
    if not targets:
        return {}
    conn = _connect()
    try:
        with conn.cursor() as cur:
            pending = _queue_aura_probes(cur, targets)
            responses = {}
            deadline = time.monotonic() + max(0.0, timeout)
            while pending and time.monotonic() < deadline:
                _read_aura_probes(cur, pending, responses)
                if pending:
                    time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
            for family_name, name in pending.values():
                responses[(family_name, name)] = {
                    "status": "error",
                    "error": "timed out waiting for the worldserver",
                    "auras": [],
                }
            return responses
    finally:
        conn.close()


def _build_auras_payload(rosters: dict, responses: dict,
                         sampled_at: int | None = None) -> dict:
    members = []
    for family_name, names in rosters.items():
        for name in names:
            response = responses.get((family_name, name), {})
            member = {
                "family": family_name,
                "name": name,
                "status": response.get("status", "error"),
                "auras": response.get("auras", []),
            }
            if "error" in response:
                member["error"] = response["error"]
            members.append(member)
    return {"sampled_at": int(time.time()) if sampled_at is None else sampled_at,
            "members": members}


def _live_auras_payload(rosters: dict) -> dict:
    """One live sample of the rosters. The route cache keeps it for a moment."""
    return _build_auras_payload(rosters, _sample_auras(rosters))


# The meter asks ONE member per family (the probe answers for the family). Its
# short window is a row of ROUTE_META, for the same reason as the auras: the
# page polls, and every poll must not become a row per family on the queue.


def _meter_probe_result(row: dict) -> dict:
    if row["status"] == "delivered" and row["result"]:
        try:
            return {"status": "online", "meter": meter.normalize(json.loads(row["result"]))}
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            return {"status": "error", "error": str(exc)}
    return {"status": "error", "error": str(row["detail"] or row["status"])}


def _sample_meter(rosters: dict, timeout: float = AURA_PROBE_TIMEOUT_SECONDS) -> dict:
    """family -> probe response, asking each family's first (leading) member."""
    targets = [(family_name, names[0]) for family_name, names in rosters.items() if names]
    if not targets:
        return {}
    conn = _connect()
    try:
        with conn.cursor() as cur:
            pending = {}
            for family_name, name in targets:
                cur.execute(
                    "INSERT INTO overseer_command "
                    "(target_name, command, kind, source) "
                    "VALUES (%s, 'meter', 'probe', 'api:meter')",
                    (name,),
                )
                pending[cur.lastrowid] = family_name
            responses = {}
            deadline = time.monotonic() + max(0.0, timeout)
            while pending and time.monotonic() < deadline:
                marks = ",".join(["%s"] * len(pending))
                query = (
                    "SELECT id, status, detail, result FROM overseer_command "  # noqa: S608 - markers contain no user input
                    f"WHERE id IN ({marks})"
                )
                cur.execute(query, tuple(pending))
                for row in cur.fetchall():
                    if row["status"] in ("pending", "claimed", "verifying"):
                        continue
                    responses[pending.pop(row["id"])] = _meter_probe_result(row)
                if pending:
                    time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))
            for family_name in pending.values():
                responses[family_name] = {
                    "status": "error",
                    "error": "timed out waiting for the worldserver",
                }
            return responses
    finally:
        conn.close()


def _live_meter_payload(rosters: dict) -> dict:
    return meter.payload(list(rosters), _sample_meter(rosters), int(time.time()))


def _fetch_profiles(names, rd: realmread.Reader | None = None) -> dict:
    """{name: {"class": id, "race": id}} for a family, from `characters`.

    WHY THIS EXISTS AT ALL. A card for a logged-out member has no snapshot row
    to describe it, so its class and race used to come from the persona table
    - which holds one family. A second family's logged-out members would
    otherwise render with no class and no race mark at all, which on a family
    that is deliberately not being driven yet is EVERY card on the tab.

    `characters` is the right source: it is where the class and race were
    decided at creation and it does not care whether anyone is logged in.

    No name from a request reaches this SQL. `names` comes from the roster,
    the same fixed list `_fetch_family` is given.
    """
    if not names:
        return {}
    holes = ", ".join(["%s"] * len(names))
    # S608: `holes` is placeholders only, one per roster name; every
    # value is bound by the driver.
    sql = (
        "SELECT name, class, race FROM characters "  # noqa: S608
        f"WHERE name IN ({holes})"
    )
    if rd is not None:
        rows = rd.must(sql, tuple(names))
        return {r["name"]: {"class": r["class"], "race": r["race"]}
                for r in rows}
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(names))
            return {r["name"]: {"class": r["class"], "race": r["race"]}
                    for r in cur.fetchall()}
    finally:
        conn.close()


def _page_version(name: str = "index.html") -> str:
    """basepath.page_version of a page as it is on disk now.

    Read per call rather than once at import: it is one small file, /api/realm
    is polled once a minute, and a value frozen at import would go on
    reporting the old page if the file were ever replaced under a running
    process.

    `page` in /api/realm is the app page's version, and `app_page` beside it
    is the same: it named the classic page's version while that page was
    served, and both fields stay so no reader of the payload loses one.
    """
    with open(os.path.join(HERE, name), "rb") as f:
        return basepath.page_version(f.read())


def _faction_sides() -> list[dict]:
    """Every family as a page side: key, names, faction and heading.

    Alliance first (the left column), then Horde, the order the Armory and
    the Bags tab draw them in; a family whose faction cannot be read keeps
    the roster's order after both. The faction and the heading are
    achievements' words, so a side here and a Chronicle chapter name a family
    the same way. No roster families at all is bonds' one family, keyed "".
    """
    groups = list(FAMILIES.families().items())
    profiles = _fetch_profiles([n for _key, names in groups for n in names])
    sides = []
    for key, names in groups:
        faction = achievements.faction_of(
            profiles[n].get("race") for n in names if n in profiles)
        sides.append({"family": key, "names": list(names),
                      "faction": faction.lower(),
                      "heading": achievements.chapter_heading(key, faction)})
    rank = {"alliance": 0, "horde": 1}
    sides.sort(key=lambda side: rank.get(side["faction"], 2))
    return sides


# Creature names for numeric aims, read once per entry per process: no
# template row changes while a realm runs, so an entry read once is read for
# good (levelroute._level_world keeps its quest rows on the same rule). An
# entry the world database does not hold is NOT remembered, so a realm that
# grows the row answers on the next render rather than never.
_CREATURE_NAMES: dict = {}


def _creature_names(fetch, entries) -> dict:
    """entry -> {"name", "subname", "place"} for the numeric aims in `entries`.

    `fetch(sql, params)` runs one statement and returns its rows as dicts, or
    [] when this world image cannot answer. Looked up after the rows are in
    hand rather than joined, because acore_world is a second schema and the
    ids on any one page are a handful (map_server._fetch_agenda states the
    same rule for quest titles). The place is the spawn's, via places, so a
    walk reads the way a player says it.
    """
    wanted = places.creature_entries(entries)
    missing = [e for e in wanted if e not in _CREATURE_NAMES]
    if missing:
        holes = ", ".join(["%s"] * len(missing))
        for row in fetch(
            places.CREATURE_NAMES_SQL.format(holes=holes), tuple(missing)
        ):
            try:
                entry = int(row["id"])
            except (KeyError, TypeError, ValueError):
                continue
            _CREATURE_NAMES[entry] = {
                "name": row.get("name") or "",
                "subname": row.get("subname") or "",
            }
        for row in fetch(
            places.CREATURE_SPAWN_SQL.format(holes=holes), tuple(missing)
        ):
            try:
                entry = int(row["entry"])
                where = places.place_at(row["map_id"], row["x"], row["y"])
            except (KeyError, TypeError, ValueError):
                continue
            if entry in _CREATURE_NAMES and "place" not in _CREATURE_NAMES[entry]:
                _CREATURE_NAMES[entry]["place"] = where
    return {e: dict(_CREATURE_NAMES[e]) for e in wanted if e in _CREATURE_NAMES}


def fetch_now_facts(names, rd: realmread.Reader | None = None):
    """name -> the facts nowstatus composes a tile's sentence from.

    Three small reads: the roster rows (job, aim), the module's intent book
    (who holds each leader's walk, and each member's state) and the steps the
    bridge stored from its own log. The step table is created by the bridge, so
    a realm that has not made it yet answers with no steps rather than failing
    the     wall. Returns False when the roster or the intent book cannot be read.
    """
    names = list(names)
    if not names:
        return {}
    holes = ", ".join(["%s"] * len(names))
    roster_sql = (
        "SELECT name, family, `lead`, enabled, job, travel_npc, learn_skill, "  # noqa: S608
        "dungeon_runs_wanted, dungeon_runs_done FROM overseer_roster "
        f"WHERE name IN ({holes})"
    )
    intent_sql = (
        "SELECT leader_name, family, current_kind, current_owner, "
        "current_target, TIMESTAMPDIFF(SECOND, current_since, NOW()) "
        "AS current_for, members_state, "
        "TIMESTAMPDIFF(SECOND, module_at, NOW()) AS module_age "
        "FROM overseer_family_intent"
    )
    if rd is not None:
        roster = rd.must(roster_sql, tuple(names))
        intents = rd.rows(intent_sql, what="overseer_family_intent")
        steps = rd.rows(nowstatus.READ_SQL, (nowstatus.KEEP_HOURS,), what="overseer_steps")
        now_at = int(rd.must("SELECT UNIX_TIMESTAMP() AS now_at")[0]["now_at"])
        creatures = _creature_names(
            lambda sql, params: [
                dict(row) for row in rd.rows(sql, params, what="creature_template")
            ],
            [r.get("current_target") for r in intents],
        )
        return nowstatus.build_facts(names, roster, intents, steps, now_at, creatures)
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(roster_sql, tuple(names))
            roster = list(cur.fetchall())
            try:
                cur.execute(intent_sql)
                intents = list(cur.fetchall())
            except pymysql.err.MySQLError as exc:
                if not (exc.args and exc.args[0] in (1054, 1146)):
                    raise
                intents = []
            try:
                cur.execute(nowstatus.READ_SQL, (nowstatus.KEEP_HOURS,))
                steps = list(cur.fetchall())
            except pymysql.err.MySQLError as exc:
                if not (exc.args and exc.args[0] in (1054, 1146)):
                    raise
                steps = []
            cur.execute("SELECT UNIX_TIMESTAMP() AS now_at")
            now_at = int(cur.fetchone()["now_at"])

            def _read(sql, params):
                try:
                    cur.execute(sql, params)
                    return [dict(row) for row in cur.fetchall()]
                except pymysql.err.MySQLError as exc:
                    if exc.args and exc.args[0] in (1054, 1146):
                        return []
                    raise

            # The creatures numeric aims walk to, named: a walk to entry 8122
            # reads the way a player says it, never a bare id.
            creatures = _creature_names(
                _read,
                [r.get("current_target") for r in intents],
            )
        return nowstatus.build_facts(names, roster, intents, steps, now_at, creatures)
    finally:
        conn.close()


def _fetch_family(names=None, rd: realmread.Reader | None = None) -> list[dict]:
    """The family's fresh snapshot rows, in one query.

    Deliberately the same 60s freshness rule as /api/map:
    a member the sweep has already removed must read as "left the world" on
    the card at the same moment they leave the map, or the two surfaces
    disagree about who is online.

    Names come from bonds via family.roster(), never from the request, so
    this is a fixed IN list of five - there is no user input in this SQL.
    """
    names = family.roster() if names is None else names
    if not names:
        return []
    holes = ", ".join(["%s"] * len(names))
    # S608: `holes` is a run of "%s" placeholders whose only input is
    # the LENGTH of the roster - five per family, from the database.
    # Every VALUE is still bound by the driver on the line below,
    # nothing from the request reaches this string, and this endpoint
    # takes no name parameter at all. Hard-coding five placeholders
    # to dodge the f-string would silently query the wrong number of
    # characters the day the family gains or loses somebody.
    sql = (
        "SELECT guid, name, level, race, class, health, max_health, "  # noqa: S608
        "in_combat, is_bot, group_leader, map_id, zone_id, pos_x, pos_y, "
        "TIMESTAMPDIFF(SECOND, updated_at, NOW()) AS age_seconds "
        "FROM overseer_snapshot "
        f"WHERE name IN ({holes}) AND updated_at > NOW() - INTERVAL 60 SECOND"
    )
    if rd is not None:
        return rd.must(sql, tuple(names))
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(names))
            return list(cur.fetchall())
    finally:
        conn.close()


# --- the Wealth and Bags view (tracker-5627fe5d) -----------------
# Everything wealth.py reads off an item, which is a far shorter list than a
# tooltip needs: a bag grid wants the picture, the colour, the price and how
# big the bag is, and nothing else. Listed once, here, so the query and the
# builder's row contract are the same list.
_WEALTH_ITEM_COLUMNS = (
    "it.name AS item_name, it.Quality AS quality, it.ItemLevel AS item_level, "
    "it.SellPrice AS sell_price, it.class, it.subclass, it.displayid, "
    "it.ContainerSlots AS container_slots, "
    # For the gear check behind the Bags tab's piles (bagfate.py): the same
    # facts the bridge's own gear rows carry.
    "it.RequiredLevel AS required_level, it.AllowableClass AS allowable_class, "
    "it.InventoryType AS inventory_type, it.bonding, ii.flags AS instance_flags, "
    "it.BagFamily AS bag_family"
)
# The Bags read adds whether a quest still needs the stack, by the vendor
# pass's own expression (bag_pressure.QUEST_NEEDED_SQL). Not in the shared
# column list above: the auction read uses that list and has no `ci`.
_WEALTH_QUEST_NEEDED = ", " + bag_pressure.QUEST_NEEDED_SQL + " AS quest_needed "

# THE MAILBOXES, one row per attachment, in the mail pass's own shape
# (bridge._MAIL_SQL) plus `checked` for the unread count. A LEFT JOIN onto
# mail_items, because a letter carrying only gold has no attachment row and an
# inner join would drop exactly the letter worth collecting. Delivery is
# answered here, where the clock is; the fold is holdings.mailboxes'.
_WEALTH_MAIL = (
    "SELECT c.name AS holder, m.id AS mail_id, m.money AS money, "
    "m.cod AS cod, m.expire_time AS expire_time, m.checked AS checked, "
    "(m.deliver_time <= UNIX_TIMESTAMP()) AS delivered, "
    "mi.item_guid AS item_guid "
    "FROM mail m "
    "JOIN characters c ON c.guid = m.receiver "
    "LEFT JOIN mail_items mi ON mi.mail_id = m.id "
    "WHERE c.name IN ({holes})"
)
# The week behind the purses, mailboxes, banks and vaults: the bridge's own
# ten-minute samples (bridge._ensure_economy_store). Bounded by subject and by
# the window the page draws; the bucketing is holdings.series'.
_WEALTH_ECONOMY = (
    "SELECT subject, kind, money, mail_letters, mail_money, mail_items, "
    "bank_items, bank_tabs, taken_at FROM overseer_economy_sample "
    "WHERE subject IN ({holes}) AND taken_at > NOW() - INTERVAL %s DAY "
    "ORDER BY taken_at"
)


def _fetch_wealth(names: list[str] | None = None) -> dict:
    """The family's purse, every inventory row they own, and the auction house.

    NOT read from overseer_snapshot and, like /api/armory, deliberately not
    subject to its 60s freshness rule: money and bags are what the core has
    SAVED, so they survive a logout and they still answer "what is he
    carrying" for somebody who is not in the world right now.

    THE INVENTORY QUERY IS UNBOUNDED BY SLOT ON PURPOSE. /api/armory asks for
    `ci.bag = 0 AND ci.slot < len(armory.EQUIPPED_SLOTS)` because it draws a
    paper doll. This view draws everything a character owns, and deciding
    which (bag, slot) pair is a bag, the backpack or the bank is exactly the
    judgement that lives in wealth.split_inventory where the suite can reach
    it. Filtering here would move that decision into SQL nothing tests.

    Names come from bonds via family.roster(), never from the request, so
    every IN list here is a fixed five with no user input in it. `names`
    widens that to every family the roster knows (FAMILIES.families()).
    """
    names = family.roster() if names is None else names
    holes = ", ".join(["%s"] * len(names))
    conn = _connect()
    try:
        with conn.cursor() as cur:
            # S608 on all three: `holes` is a run of "%s" placeholders whose
            # only input is the LENGTH of family.roster() - a constant five,
            # from bonds. Every VALUE is still bound by the driver, and this
            # endpoint takes no parameters at all.
            cur.execute(
                "SELECT c.name, c.level, c.class, c.race, c.money "  # noqa: S608
                f"FROM characters c WHERE c.name IN ({holes})",
                tuple(names),
            )
            char_rows = list(cur.fetchall())
            # The item's name, quality, price and container size live in the
            # WORLD database, not this one, so this is the same cross-schema
            # join panel's inventory query already makes. LEFT, so a custom
            # or removed item still occupies its slot rather than vanishing
            # out of a fullness count that exists to be believed.
            # ci.item is the item_instance guid, and it is what the rows
            # INSIDE a bag name in their own `bag` column: without it there
            # is no way to tell which container an item is in.
            cur.execute(
                "SELECT c.name, ci.bag, ci.slot, ci.item AS item_guid, "  # noqa: S608
                "ii.itemEntry AS entry, ii.count, "
                f"{_WEALTH_ITEM_COLUMNS}{_WEALTH_QUEST_NEEDED}"
                "FROM characters c "
                "JOIN character_inventory ci ON ci.guid = c.guid "
                "JOIN item_instance ii ON ii.guid = ci.item "
                "LEFT JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
                f"WHERE c.name IN ({holes})",
                tuple(names),
            )
            inventory_rows = list(cur.fetchall())
            # auctionhouse holds LIVE auctions only - the core deletes the row
            # when one completes - and it keys owner and bidder by character
            # guid, so both are joined back to a name here rather than left as
            # numbers the builder would have to resolve. Two IN lists: their
            # own listings, and anything they are the top bidder on.
            cur.execute(
                "SELECT a.id, a.startbid, a.lastbid, a.buyoutprice, "  # noqa: S608
                "a.deposit, a.time, o.name AS owner_name, b.name AS buyer_name, "
                "ii.itemEntry AS entry, ii.count, "
                f"{_WEALTH_ITEM_COLUMNS} "
                "FROM auctionhouse a "
                "JOIN item_instance ii ON ii.guid = a.itemguid "
                "LEFT JOIN characters o ON o.guid = a.itemowner "
                "LEFT JOIN characters b ON b.guid = a.buyguid "
                "LEFT JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
                f"WHERE o.name IN ({holes}) OR b.name IN ({holes})",
                tuple(names) * 2,
            )
            auction_rows = list(cur.fetchall())
            # WHETHER THERE IS A GUILD AT ALL, asked rather than assumed. The
            # guild bank panel says there is no guild bank because there is no
            # guild, and that sentence has to stop being drawn on the day
            # somebody makes one - which a constant in the builder could never
            # do. An INNER JOIN, so no rows means nobody is in a guild.
            cur.execute(
                "SELECT c.name, g.guildid AS guild_id, g.name AS guild_name, "  # noqa: S608
                "g.BankMoney AS bank_money "
                "FROM characters c "
                "JOIN guild_member gm ON gm.guid = c.guid "
                "JOIN guild g ON g.guildid = gm.guildid "
                f"WHERE c.name IN ({holes})",
                tuple(names),
            )
            guild_rows = list(cur.fetchall())
            # The bank panel needs the persisted vault facts, not an inferred
            # empty state. Keep this adapter read-only and fail closed for an
            # old realm whose core predates the guild-bank tables.
            guild_bank_rows = None
            guild_bank_right_rows = None
            guild_ids = sorted({row.get("guild_id") for row in guild_rows
                                if row.get("guild_id") is not None})
            if guild_ids:
                bank_holes = ", ".join(["%s"] * len(guild_ids))
                try:
                    cur.execute(
                        "SELECT t.guildid AS guild_id, t.TabId AS tab_id, "
                        "t.TabName AS tab_name, "
                        "COUNT(i.item_guid) AS item_count "
                        "FROM guild_bank_tab t "
                        "LEFT JOIN guild_bank_item i "
                        "ON i.guildid = t.guildid AND i.TabId = t.TabId "
                        f"WHERE t.guildid IN ({bank_holes}) "
                        "GROUP BY t.guildid, t.TabId, t.TabName "
                        "ORDER BY t.guildid, t.TabId",  # noqa: S608
                        tuple(guild_ids),
                    )
                    guild_bank_rows = list(cur.fetchall())
                except pymysql.err.MySQLError as exc:
                    if exc.args and exc.args[0] in (1054, 1146):
                        log.warning("guild bank tables are unavailable")
                    else:
                        raise
                try:
                    cur.execute(
                        "SELECT guildid AS guild_id, rid AS rank_id, "
                        "TabId AS tab_id, gbright AS rights "
                        "FROM guild_bank_right "
                        f"WHERE guildid IN ({bank_holes}) "
                        "ORDER BY guildid, TabId, rid",  # noqa: S608
                        tuple(guild_ids),
                    )
                    guild_bank_right_rows = list(cur.fetchall())
                except pymysql.err.MySQLError as exc:
                    if exc.args and exc.args[0] in (1054, 1146):
                        log.warning("guild bank rights are unavailable")
                    else:
                        raise
            mail_rows, economy_rows = _fetch_wealth_holdings(cur, names, guild_rows)
    finally:
        conn.close()
    return {"char_rows": char_rows, "inventory_rows": inventory_rows,
            "auction_rows": auction_rows, "guild_rows": guild_rows,
            "guild_bank_rows": guild_bank_rows,
            "guild_bank_right_rows": guild_bank_right_rows,
            "mail_rows": mail_rows, "economy_rows": economy_rows}


def _fetch_wealth_holdings(cur, names: list[str], guild_rows: list[dict]) -> tuple:
    """The mailboxes and the sampled week, on the Bags read's own cursor.

    Both fail closed to None on a realm without the table (the bridge creates
    the sample table on its first start), and the builder says so in words
    rather than drawing an empty mailbox or a flat line.
    """
    holes = ", ".join(["%s"] * len(names))
    mail_rows = None
    try:
        cur.execute(_WEALTH_MAIL.format(holes=holes), tuple(names))  # noqa: S608
        mail_rows = list(cur.fetchall())
    except pymysql.err.MySQLError as exc:
        if exc.args and exc.args[0] in (1054, 1146):
            log.warning("wealth: the mail tables are unavailable")
        else:
            raise
    economy_rows = None
    subjects = list(names) + sorted({row["guild_name"] for row in guild_rows
                                     if row.get("guild_name")})
    try:
        cur.execute(
            _WEALTH_ECONOMY.format(holes=", ".join(["%s"] * len(subjects))),  # noqa: S608
            (*subjects, holdings.HISTORY_DAYS),
        )
        economy_rows = list(cur.fetchall())
    except pymysql.err.MySQLError as exc:
        if exc.args and exc.args[0] in (1054, 1146):
            log.warning("wealth: overseer_economy_sample is unavailable")
        else:
            raise
    return mail_rows, economy_rows


# Everything a tooltip draws, straight off item_template. Listed once, here,
# so the query and the builder's row contract are the same list.
_ITEM_TEMPLATE_COLUMNS = (
    "it.name AS item_name, it.Quality AS quality, it.ItemLevel AS item_level, "
    "it.RequiredLevel AS required_level, it.MaxDurability AS max_durability, "
    "it.displayid, it.class, it.subclass, it.InventoryType AS inventory_type, "
    "it.armor, it.block, it.bonding, it.itemset, it.SellPrice AS sell_price, "
    "it.AllowableClass AS allowable_class, it.description, "
    "it.dmg_min1, it.dmg_max1, it.delay, it.dmg_min2, it.dmg_max2, it.dmg_type2, "
    "it.holy_res, it.fire_res, it.nature_res, it.frost_res, it.shadow_res, it.arcane_res, "
    + ", ".join(f"it.stat_type{n}, it.stat_value{n}" for n in range(1, 11)) + ", "
    + ", ".join(f"it.spellid_{n}, it.spelltrigger_{n}" for n in range(1, 6))
)


def _fetch_upgrade_items(ids: list[int]) -> dict[int, dict]:
    """item_template rows for every item a spec's lists name, by entry.

    Read from the world database like the tooltip columns above, and like
    /api/armory not subject to the 60s freshness rule: the lists are a fixed
    snapshot and the template is static. `ids` comes from the committed lists
    in data/bis, never from the request.
    """
    if not ids:
        return {}
    holes = ", ".join(["%s"] * len(ids))
    conn = _connect()
    try:
        with conn.cursor() as cur:
            # S608: placeholders only, one per list entry; the values are bound.
            cur.execute(
                "SELECT it.entry, it.name AS item_name, it.InventoryType AS inventory_type, "  # noqa: S608
                "it.armor, it.block, it.dmg_min1, it.dmg_max1, it.delay, "
                "it.holy_res, it.fire_res, it.nature_res, it.frost_res, "
                "it.shadow_res, it.arcane_res, "
                + ", ".join(f"it.stat_type{n}, it.stat_value{n}" for n in range(1, 11))
                + ", "
                + ", ".join(f"it.spellid_{n}, it.spelltrigger_{n}" for n in range(1, 6))
                + f" FROM acore_world.item_template it WHERE it.entry IN ({holes})",
                tuple(ids),
            )
            return {int(r["entry"]): r for r in cur.fetchall()}
    finally:
        conn.close()


_NOT_A_GUILD_MEMBER = {"error": "not a guild member"}


def upgrades_payload(wanted: str) -> tuple[int, dict]:
    """(status, payload) for /api/upgrades?name=`wanted`.

    The gate and the build of the upgrade tracker (#541), apart from the
    handler so /api/v2/upgrades can extend the same payload rather than copy
    it. A name that fails the world's rule, is not on a family guild's roster
    or is not present is a 404.
    """
    if not FAMILIES.may_answer(wanted):
        return 404, dict(_NOT_A_GUILD_MEMBER)
    fetched = _fetch_armory([wanted])
    fetched.pop("equip_event_rows")
    payload = armory.build_armory(**fetched, book=BOOK, items=ITEMS,
                                  families=[("", [wanted])])
    member = (payload.get("members") or [None])[0]
    if not member or not member.get("present"):
        return 404, dict(_NOT_A_GUILD_MEMBER)
    spec, _note = gearupgrades.choose_spec(
        member.get("class"), (member.get("spec") or {}).get("primary"))
    ids = gearupgrades.all_list_ids(spec) if spec else []
    return 200, gearupgrades.build(
        member, fetched["equipment_rows"], _fetch_upgrade_items(ids),
        list(armory.EQUIPPED_SLOTS), book=ITEMS)


# --- /api/item: where one item comes from ---------------------------------
#
# Item data is static, so the answer is kept in-process, bounded. A restart
# empties it; the world database is the only source of truth.
_ITEM_CACHE = itemsource.BoundedCache(2048)
_ITEM_CACHE_LOCK = threading.Lock()
# Loot tables name an item once per creature or chest, and a common item is in
# thousands. Only the best of them are looked up for spawn maps.
_ITEM_LOOT_LOOKUP_CAP = 300


def _holes(values) -> str:
    return ", ".join(["%s"] * len(values))


def _fetch_item_sources(entry: int) -> dict | None:
    """item_template row plus every world row that says where it comes from.

    None when the world does not know the item. Every value is bound; the
    only interpolated text is runs of "%s" sized by lists this function built.
    """
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT it.entry, {_ITEM_TEMPLATE_COLUMNS}, it.BuyPrice AS buy_price "  # noqa: S608
                "FROM acore_world.item_template it WHERE it.entry = %s",
                (entry,),
            )
            item = cur.fetchone()
            if not item:
                return None
            rows: dict = {"buy_price": item.get("buy_price")}
            # S608 below: group counts are scalar subqueries over the same
            # table, keyed by its own primary key prefix.
            cur.execute(
                "SELECT l.Entry AS entry, l.Chance AS chance, l.GroupId AS group_id, "  # noqa: S608
                "(SELECT SUM(s.Chance = 0) FROM acore_world.{t} s "
                " WHERE s.Entry = l.Entry AND s.GroupId = l.GroupId AND s.Reference = 0) AS zeros, "
                "(SELECT SUM(s.Chance) FROM acore_world.{t} s "
                " WHERE s.Entry = l.Entry AND s.GroupId = l.GroupId AND s.Reference = 0) AS explicit "
                "FROM acore_world.{t} l WHERE l.Item = %s AND l.Reference = 0".format(
                    t="creature_loot_template"),
                (entry,),
            )
            rows["loot_direct"] = list(cur.fetchall())
            cur.execute(
                "SELECT l.Entry AS entry, l.Chance AS chance, l.GroupId AS group_id, "  # noqa: S608
                "(SELECT SUM(s.Chance = 0) FROM acore_world.reference_loot_template s "
                " WHERE s.Entry = l.Entry AND s.GroupId = l.GroupId AND s.Reference = 0) AS zeros, "
                "(SELECT SUM(s.Chance) FROM acore_world.reference_loot_template s "
                " WHERE s.Entry = l.Entry AND s.GroupId = l.GroupId AND s.Reference = 0) AS explicit "
                "FROM acore_world.reference_loot_template l "
                "WHERE l.Item = %s AND l.Reference = 0",
                (entry,),
            )
            rows["loot_via_ref"] = list(cur.fetchall())
            refs = sorted({int(r["entry"]) for r in rows["loot_via_ref"]})
            rows["ref_users"] = []
            if refs:
                cur.execute(
                    "SELECT Entry AS entry, Reference AS reference, Chance AS chance "  # noqa: S608
                    "FROM acore_world.creature_loot_template "
                    f"WHERE Reference IN ({_holes(refs)})",
                    tuple(refs),
                )
                rows["ref_users"] = list(cur.fetchall())
            chances = itemsource.loot_chances(
                rows["loot_direct"], rows["loot_via_ref"], rows["ref_users"])
            lootids = sorted(chances, key=lambda k: -chances[k])[:_ITEM_LOOT_LOOKUP_CAP]
            rows["creatures"] = []
            if lootids:
                cur.execute(
                    "SELECT ct.entry, ct.name, ct.lootid, "  # noqa: S608
                    "MIN(cr.map) AS map, MIN(cr.zoneId) AS zone "
                    "FROM acore_world.creature_template ct "
                    "LEFT JOIN acore_world.creature cr ON cr.id = ct.entry "
                    f"WHERE ct.lootid IN ({_holes(lootids)}) "
                    "GROUP BY ct.entry, ct.name, ct.lootid",
                    tuple(lootids),
                )
                rows["creatures"] = list(cur.fetchall())
            cur.execute(
                "SELECT got.name, l.Chance AS chance, l.GroupId AS group_id, "  # noqa: S608
                "(SELECT SUM(s.Chance = 0) FROM acore_world.gameobject_loot_template s "
                " WHERE s.Entry = l.Entry AND s.GroupId = l.GroupId AND s.Reference = 0) AS zeros, "
                "(SELECT SUM(s.Chance) FROM acore_world.gameobject_loot_template s "
                " WHERE s.Entry = l.Entry AND s.GroupId = l.GroupId AND s.Reference = 0) AS explicit, "
                "MIN(go.map) AS map, MIN(go.zoneId) AS zone "
                "FROM acore_world.gameobject_loot_template l "
                "JOIN acore_world.gameobject_template got ON got.type = 3 AND got.Data1 = l.Entry "
                "LEFT JOIN acore_world.gameobject go ON go.id = got.entry "
                "WHERE l.Item = %s AND l.Reference = 0 "
                "GROUP BY got.entry, got.name, l.Entry, l.Chance, l.GroupId LIMIT 40",
                (entry,),
            )
            rows["objects"] = list(cur.fetchall())
            reward_cols = ("RewardItem1", "RewardItem2", "RewardItem3", "RewardItem4",
                           "RewardChoiceItemID1", "RewardChoiceItemID2",
                           "RewardChoiceItemID3", "RewardChoiceItemID4",
                           "RewardChoiceItemID5", "RewardChoiceItemID6")
            cur.execute(
                "SELECT q.ID AS id, q.LogTitle AS title, q.QuestLevel AS level, "  # noqa: S608
                "q.QuestSortID AS zone_id, MIN(ct.name) AS giver "
                "FROM acore_world.quest_template q "
                "LEFT JOIN acore_world.creature_queststarter qs ON qs.quest = q.ID "
                "LEFT JOIN acore_world.creature_template ct ON ct.entry = qs.id "
                "WHERE " + " OR ".join(f"q.{c} = %s" for c in reward_cols)
                + " GROUP BY q.ID, q.LogTitle, q.QuestLevel, q.QuestSortID LIMIT 40",
                (entry,) * len(reward_cols),
            )
            rows["quests"] = list(cur.fetchall())
            cur.execute(
                "SELECT ct.name AS npc, v.ExtendedCost AS extended_cost, "
                "MIN(cr.map) AS map, MIN(cr.zoneId) AS zone "
                "FROM acore_world.npc_vendor v "
                "JOIN acore_world.creature_template ct ON ct.entry = v.entry "
                "LEFT JOIN acore_world.creature cr ON cr.id = ct.entry "
                "WHERE v.item = %s "
                "GROUP BY ct.entry, ct.name, v.ExtendedCost LIMIT 60",
                (entry,),
            )
            rows["vendors"] = list(cur.fetchall())
            tokens = itemsource.token_ids(
                [v.get("extended_cost") for v in rows["vendors"]], ITEM_COSTS)
            rows["token_names"] = {}
            if tokens:
                cur.execute(
                    "SELECT entry, name FROM acore_world.item_template "  # noqa: S608
                    f"WHERE entry IN ({_holes(tokens)})",
                    tuple(tokens),
                )
                rows["token_names"] = {
                    int(t["entry"]): t["name"] for t in cur.fetchall()}
    finally:
        conn.close()
    return {"item": item, "rows": rows}


def _item_payload(entry: int) -> dict | None:
    """The /api/item answer for one entry, from cache or the world."""
    with _ITEM_CACHE_LOCK:
        hit = _ITEM_CACHE.get(entry)
    if hit is not None:
        return hit
    fetched = _fetch_item_sources(entry)
    if fetched is None:
        return None
    # recap.item_payload is what the Armory's own item lists use, so the
    # tooltip and the wowhead link are the ones it already draws.
    shaped = recap.item_payload(entry, fetched["item"], ITEMS.icons, ITEMS)
    payload = itemsource.build_item(
        entry, shaped, fetched["rows"], craftbook=CRAFTBOOK,
        skill_names={v: k.title() for k, v in goals.SKILL_IDS.items()},
        dungeons=achievements.MAP_NAMES, zones=ZONE_NAMES,
        costs=ITEM_COSTS)
    with _ITEM_CACHE_LOCK:
        _ITEM_CACHE.put(entry, payload)
    return payload


# The guild sections under the Armory's pairs: how big each family guild is,
# bound to the guilds the families are in, read from the database. Whether a
# name belongs to one (the only names /api/armory/member will draw) is
# FAMILIES.may_answer (families.py); a name from the request is only ever
# compared against that set, never trusted.
_ARMORY_GUILD_SIZES = (
    "SELECT g.name, COUNT(*) AS size FROM guild g "
    "JOIN guild_member gm ON gm.guildid = g.guildid "
    "WHERE g.guildid IN (SELECT gm2.guildid FROM guild_member gm2 "
    "JOIN characters c2 ON c2.guid = gm2.guid WHERE c2.name IN ({holes})) "
    "GROUP BY g.guildid, g.name"
)
def _fetch_guild_sizes(names: list[str]) -> dict[str, int]:
    if not names:
        return {}
    holes = ", ".join(["%s"] * len(names))
    conn = _connect()
    try:
        with conn.cursor() as cur:
            # S608: placeholders only, one per roster name.
            cur.execute(_ARMORY_GUILD_SIZES.format(holes=holes),  # noqa: S608
                        tuple(names))
            return {r["name"]: int(r["size"]) for r in cur.fetchall()}
    finally:
        conn.close()


# EVERY MEMBER OF EVERY FAMILY GUILD, ONE ROW PER WORN ITEM (the Lineup tab's
# gear table). The guilds are the ones the roster's names are in, as the
# database reports them, exactly as LINEUP_GUILD binds them; nothing from the
# request reaches it. A member wearing nothing still comes back once, with a
# NULL slot. Online and life are not read here: _fetch_guild_gear adds
# apiv2.presence's reading, the one the roster and the Guild page serve.
# S608 below: the one concatenation is the talents column, a module constant.
_GUILD_GEAR = (
    "SELECT g.name AS guild_name, c.name, c.level, c.class AS class_id, "  # noqa: S608
    "c.money, "
    + raidroles.TALENTS_COLUMN + ", "
    "ci.slot, it.ItemLevel AS item_level, it.name AS item_name, "
    "it.entry AS item_entry, it.Quality AS item_quality "
    "FROM guild g JOIN guild_member gm ON gm.guildid = g.guildid "
    "JOIN characters c ON c.guid = gm.guid "
    "LEFT JOIN character_inventory ci ON ci.guid = c.guid "
    "AND ci.bag = 0 AND ci.slot < {slots} "
    "LEFT JOIN item_instance ii ON ii.guid = ci.item "
    "LEFT JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE g.guildid IN (SELECT gm2.guildid FROM guild_member gm2 "
    "JOIN characters c2 ON c2.guid = gm2.guid WHERE c2.name IN ({holes}))"
)


def _fetch_guild_gear() -> list[dict]:
    """The rows guildgear.build reads, for every family guild at once, each
    with its member's `online` and `life` from apiv2.presence."""
    names = FAMILIES.names()
    if not names:
        return []
    holes = ", ".join(["%s"] * len(names))
    with realmread.Session(_connect) as rd:
        # S608: placeholders only, one per roster name; the slot bound is
        # the length of a constant list.
        rows = rd.must(_GUILD_GEAR.format(  # noqa: S608
            holes=holes, slots=len(armory.EQUIPPED_SLOTS)), tuple(names))
        readings = v2_presence.of(rd, [r["name"] for r in rows])
    for r in rows:
        reading = readings[r["name"]]
        r["online"], r["life"] = reading["online"], reading["life"]
    return rows


# EVERY MEMBER OF EVERY FAMILY GUILD AND THE TRADES THEY HOLD (#2157), the same
# guilds _GUILD_GEAR binds. The skill join is a LEFT JOIN restricted to the
# profession ids, so a member with no trade comes back once with a NULL skill
# rather than dropping out. Read-only; nothing from the request reaches it.
_GUILD_PROFESSIONS = (
    "SELECT g.name AS guild_name, c.name, k.skill, k.value, k.`max` "  # noqa: S608
    "FROM guild g JOIN guild_member gm ON gm.guildid = g.guildid "
    "JOIN characters c ON c.guid = gm.guid "
    "LEFT JOIN character_skills k ON k.guid = c.guid AND k.skill IN ({ids}) "
    "WHERE g.guildid IN (SELECT gm2.guildid FROM guild_member gm2 "
    "JOIN characters c2 ON c2.guid = gm2.guid WHERE c2.name IN ({holes}))"
)


def _fetch_guild_professions() -> list[dict]:
    """The rows armory.guild_professions reads, for every family guild."""
    names = FAMILIES.names()
    if not names:
        return []
    holes = ", ".join(["%s"] * len(names))
    ids = tuple(armory.PROFESSION_NAMES)
    with realmread.Session(_connect) as rd:
        # S608: placeholders only; every value is bound.
        return rd.must(_GUILD_PROFESSIONS.format(  # noqa: S608
            ids=", ".join(["%s"] * len(ids)), holes=holes), (*ids, *names))


def _fetch_guild_routing() -> dict:
    """The gearrouting payload for every family guild at once: the routing
    dry run, its headline and its lines. A world without the raid-spec
    table reads the spent talents alone, the bridge's own fallback."""
    names = FAMILIES.names()
    if not names:
        report = gearrouting.plan((), ())
        return gearrouting.build(report)
    with realmread.Session(_connect) as rd:
        wearers, gear, bank = gearroutingread.read(rd, names)
    report = gearrouting.plan(wearers, gear, bank_rows=bank, keep_names=gearroutingread.KEEPS)
    payload = gearrouting.build(report)
    payload["headline"] = gearrouting.headline(report)
    payload["lines"] = gearrouting.lines(report)
    # What an executor WOULD write for these routes: read-only, nothing is
    # inserted anywhere (gearroutingexec.py).
    who = gearroutingexec.members_to_read(
        report, [str(r.get("name") or "") for r in wearers]
    )
    if who and report.routes:
        marks = ", ".join(["%s"] * len(who))
        with realmread.Session(_connect) as rd:
            where = rd.rows(
                gearroutingexec.POSITIONS_SQL.format(holes=marks),  # noqa: S608 - holes is a generated placeholder list; names are bound
                tuple(who),
                what="routing positions",
            )
            room = rd.rows(
                gearroutingexec.ROOM_SQL.format(holes=marks),  # noqa: S608 - holes is a generated placeholder list; names are bound
                tuple(who) * 2,
                what="routing bag room",
            )
        world = gearroutingexec.world_from_rows(gear, where, room, family=names)
        payload["execution"] = gearroutingexec.dry_run_view(report, world)
    else:
        payload["execution"] = gearroutingexec.dry_run_view(report, gearroutingexec.World())
    return payload


def _fetch_armory(names: list[str] | None = None) -> dict:
    """The family's saved gear, talents and stats, in a handful of queries.

    NOT read from overseer_snapshot, and deliberately NOT subject to its 60s
    freshness rule. Gear and talents are what the core has SAVED, so they
    survive a logout and they still answer "what is he carrying" for someone
    who is not in the world right now - which is a good part of the reason to
    open the tab. It also means this endpoint keeps answering while the
    worldserver is down, because nothing here needs the worldserver.

    Names come from bonds via family.roster(), never from the request, so all
    three of these are a fixed IN list of five with no user input in them.
    `names` widens that to every family the roster knows, or narrows it to
    one guildmate the handler has already checked; neither comes from the
    request as such.
    """
    names = family.roster() if names is None else names
    holes = ", ".join(["%s"] * len(names))
    with realmread.Session(_connect) as rd:
        # S608 on all three: `holes` is a run of "%s" placeholders whose
        # only input is the LENGTH of family.roster() - a constant five,
        # from bonds. Every VALUE is still bound by the driver, and this
        # endpoint takes no parameters at all. Same reasoning, and the
        # same refusal to hard-code five, as _fetch_family.
        # The guild is a LEFT JOIN because most of the family are in
        # none, and a character in no guild is a character with no
        # guild line, not a missing row.
        char_rows = rd.must(
            "SELECT c.name, c.level, c.race, c.class, c.gender, "
            "(presence.name IS NOT NULL) AS online, "  # noqa: S608
            "c.activeTalentGroup, c.totalKills, g.name AS guild, "
            # The face the character was made with, for the 3D model:
            # five indexes into the race's choice lists (armory.viewer_model).
            "c.skin, c.face, c.hairStyle, c.hairColor, c.facialStyle "
            "FROM characters c "
            + v2_presence.snapshot_join("c", "presence")
            + "LEFT JOIN guild_member gm ON gm.guid = c.guid "
            "LEFT JOIN guild g ON g.guildid = gm.guildid "
            f"WHERE c.name IN ({holes})",
            tuple(names),
        )
        # The item's name, quality and level live in the WORLD database,
        # not this one, so this is a cross-schema join - the same one
        # panel's inventory query already makes. LEFT, so a custom or
        # removed item still reports as equipped rather than as an empty
        # slot. bag = 0 and the slot bound are the equipped paper doll;
        # the bound comes from armory so the query and the grid cannot
        # disagree about how many slots there are.
        # enchantments and randomPropertyId are the item INSTANCE's:
        # they are what makes this belt a "Belt of the Tiger" and not
        # the template's plain belt, and they are where half the family's
        # stats actually live.
        equipment_rows = rd.must(
            "SELECT c.name, ci.slot, ii.itemEntry AS entry, "  # noqa: S608
            "ii.durability, ii.enchantments, "
            "ii.randomPropertyId AS random_property_id, "
            f"{_ITEM_TEMPLATE_COLUMNS} "
            "FROM characters c "
            "JOIN character_inventory ci ON ci.guid = c.guid "
            "AND ci.bag = 0 AND ci.slot < %s "
            "JOIN item_instance ii ON ii.guid = ci.item "
            "LEFT JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
            f"WHERE c.name IN ({holes})",
            (len(armory.EQUIPPED_SLOTS), *names),
        )
        # The equip record, for the provenance line under each item. It is
        # guarded where the reads above are not, and for a reason: those
        # are core tables that are always there, and overseer_event is
        # written by the in-world module, so a realm whose schema predates
        # it must still get a paper doll. A grid with no provenance is a
        # thinner tab; a 503 is a blank one (tracker-ad69e9f0).
        equip_event_rows = rd.rows(
            _RECAP_EQUIPS.format(holes=holes), tuple(names), what="overseer_event")
        # The set a piece belongs to lists its other pieces by entry, and
        # the tooltip names them: one more query, bounded by the sets
        # anybody is actually wearing (usually none).
        sets = sorted({r["itemset"] for r in equipment_rows if r["itemset"]})
        set_rows: list[dict] = []
        if sets:
            set_holes = ", ".join(["%s"] * len(sets))
            set_rows = rd.must(
                "SELECT entry, name AS item_name "  # noqa: S608
                "FROM acore_world.item_template "
                f"WHERE itemset IN ({set_holes})",
                tuple(sets),
            )
        talent_rows = rd.must(
            "SELECT c.name, t.spell, t.specMask "  # noqa: S608
            "FROM characters c JOIN character_talent t ON t.guid = c.guid "
            f"WHERE c.name IN ({holes})",
            tuple(names),
        )
        # character_stats is the core's own derived numbers - written on
        # save when PlayerSave.Stats.MinLevel allows, so a member may
        # have no row yet. The builder falls back to base + gear for
        # what it can and says "unavailable" for the rest.
        stats_rows = rd.must(
            "SELECT c.name, s.maxhealth, s.maxpower1, s.maxpower2, "  # noqa: S608
            "s.maxpower4, s.maxpower7, s.strength, s.agility, s.stamina, "
            "s.intellect, s.spirit, s.armor, s.blockPct, s.dodgePct, "
            "s.parryPct, s.critPct, s.rangedCritPct, s.spellCritPct, "
            "s.attackPower, s.rangedAttackPower, s.spellPower "
            "FROM characters c JOIN character_stats s ON s.guid = c.guid "
            f"WHERE c.name IN ({holes})",
            tuple(names),
        )
        # The base stats a race and class have at a level, for the
        # fallback. Two world tables, joined on nothing: the race row is
        # a flat modifier added to every level of the class row.
        base_rows = rd.must(
            "SELECT r.Race AS race, cs.Class AS class, cs.Level AS level, "  # noqa: S608
            "cs.BaseHP AS health, cs.BaseMana AS mana, "
            "cs.Strength + r.Strength AS strength, cs.Agility + r.Agility AS agility, "
            "cs.Stamina + r.Stamina AS stamina, cs.Intellect + r.Intellect AS intellect, "
            "cs.Spirit + r.Spirit AS spirit "
            "FROM acore_world.player_class_stats cs "
            "JOIN acore_world.player_race_stats r "
            "JOIN characters c ON c.class = cs.Class AND c.level = cs.Level "
            "AND c.race = r.Race "
            f"WHERE c.name IN ({holes})",
            tuple(names),
        )
        # The trades a member holds, with the rank trained to (`max`, backticked
        # as in _TRADE_SKILLS). The ids are armory.PROFESSION_NAMES, bound as
        # values; character_skills also holds languages and weapon skills.
        skill_ids = tuple(armory.PROFESSION_NAMES)
        skill_rows = rd.must(
            "SELECT c.name, k.skill, k.value, k.`max` "  # noqa: S608
            "FROM characters c JOIN character_skills k ON k.guid = c.guid "
            f"WHERE c.name IN ({holes}) "
            f"AND k.skill IN ({', '.join(['%s'] * len(skill_ids))})",
            (*names, *skill_ids),
        )
    return {"equip_event_rows": equip_event_rows,
            "char_rows": char_rows, "equipment_rows": equipment_rows,
            "talent_rows": talent_rows, "stats_rows": stats_rows,
            "base_rows": base_rows, "set_rows": set_rows,
            "skill_rows": skill_rows}


# WHERE EACH WORN ITEM CAME FROM (#371), for the character sheet's tooltip.
# The event read takes this member's own rows and every hand-over that names
# them as the receiver; the story columns arrive in a later migration than the
# table, so a realm without them falls back to the plain columns and loses
# only the guid join and the hand-overs.
_ORIGIN_WORN = (
    "SELECT ci.item AS item_guid, ii.itemEntry AS entry FROM characters c "
    "JOIN character_inventory ci ON ci.guid = c.guid AND ci.bag = 0 "
    "AND ci.slot < %s JOIN item_instance ii ON ii.guid = ci.item "
    "WHERE c.name = %s"
)
_ORIGIN_COLUMNS = (
    "SELECT e.id, e.character_name, e.kind, e.subject_id, e.subject_name, "
    "e.subject_quality, e.detail, e.map, e.zone, e.first_seen, e.last_seen{story} "
    "FROM overseer_event e "
)
_ORIGIN_STORY = ", e.item_guid, e.counterpart, e.via, e.source"
_ORIGIN_OWN = (
    "WHERE e.character_name = %s AND e.kind IN "
    "('item_loot', 'item_given', 'item_equip', 'quest_reward', 'craft')"
)
_ORIGIN_GIVEN = "WHERE e.kind = 'item_given' AND e.counterpart = %s"
# Purchases this service asked for and the module read back as bought. The
# kind comes first, for the (kind, status, updated_at) index.
_ORIGIN_BUYS = (
    "SELECT kind, result, created_at, updated_at FROM overseer_command "
    "WHERE kind IN ('buy', 'auction') AND target_name = %s "
    "AND result LIKE %s"
)


def _fetch_gear_origin(name: str) -> dict:
    """The rows gearorigin.origins reads for one member; never raises on a
    realm whose overseer tables are missing or older (1146, 1054)."""
    with realmread.Session(_connect) as rd:
        worn = rd.must(_ORIGIN_WORN, (len(armory.EQUIPPED_SLOTS), name))
        event_rows = rd.rows(
            _ORIGIN_COLUMNS.format(story=_ORIGIN_STORY) + _ORIGIN_OWN,
            (name,), fallback=_ORIGIN_COLUMNS.format(story="") + _ORIGIN_OWN,
            what="overseer_event")
        # Hand-overs TO this member need the counterpart column; without
        # it there are none to read.
        event_rows += rd.rows(
            _ORIGIN_COLUMNS.format(story=_ORIGIN_STORY) + _ORIGIN_GIVEN,
            (name,), what="overseer_event")
        command_rows = rd.rows(
            _ORIGIN_BUYS, (name, '%"outcome":"bought"%'), what="overseer_command")
        quest_ids = sorted({int(r["subject_id"]) for r in event_rows
                            if r["kind"] == gearorigin.QUEST_REWARD})
        quest_rows = []
        if quest_ids:
            qholes = ", ".join(["%s"] * len(quest_ids))
            quest_rows = rd.must(
                "SELECT ID, RewardItem1, RewardItem2, RewardItem3, RewardItem4, "  # noqa: S608
                "RewardAmount1, RewardAmount2, RewardAmount3, RewardAmount4, "
                "RewardChoiceItemID1, RewardChoiceItemID2, RewardChoiceItemID3, "
                "RewardChoiceItemID4, RewardChoiceItemID5, RewardChoiceItemID6 "
                f"FROM acore_world.quest_template WHERE ID IN ({qholes})",
                tuple(quest_ids),
            )
    return {"worn": worn, "event_rows": event_rows, "command_rows": command_rows,
            "quest_rewards": achievements.quest_rewards_from_rows(quest_rows)}


# The quest log query, written out rather than generated. Forty column
# spellings in one string is not pretty, but the alternative - building the
# list in a loop - means the one place a person goes to check what this query
# reads no longer says what it reads. bridge.py's _QUEST_SQL makes the same
# choice for the same reason.
#
# The two %s are filled in with runs of "%s" placeholders sized by
# len(family.roster()) and len(questlog.IN_LOG) - both constants from this
# codebase, neither from the request. Every VALUE is still bound by the
# driver, and this endpoint takes no parameters at all.
_QUESTLOG_SQL = (
    "SELECT c.name, q.quest, q.status, "
    "q.mobcount1, q.mobcount2, q.mobcount3, q.mobcount4, "
    "q.itemcount1, q.itemcount2, q.itemcount3, "
    "q.itemcount4, q.itemcount5, q.itemcount6, q.playercount, "
    "t.LogTitle, t.QuestLevel, t.RequiredPlayerKills, "
    "t.RequiredNpcOrGo1, t.RequiredNpcOrGo2, "
    "t.RequiredNpcOrGo3, t.RequiredNpcOrGo4, "
    "t.RequiredNpcOrGoCount1, t.RequiredNpcOrGoCount2, "
    "t.RequiredNpcOrGoCount3, t.RequiredNpcOrGoCount4, "
    "t.RequiredItemId1, t.RequiredItemId2, t.RequiredItemId3, "
    "t.RequiredItemId4, t.RequiredItemId5, t.RequiredItemId6, "
    "t.RequiredItemCount1, t.RequiredItemCount2, t.RequiredItemCount3, "
    "t.RequiredItemCount4, t.RequiredItemCount5, t.RequiredItemCount6, "
    "t.ObjectiveText1, t.ObjectiveText2, t.ObjectiveText3, t.ObjectiveText4 "
    "FROM characters c "
    "JOIN character_queststatus q ON q.guid = c.guid "
    "JOIN acore_world.quest_template t ON t.ID = q.quest "
    "WHERE c.name IN (%s) AND q.status IN (%s)"
)


def _fetch_names(cur, table: str, entries: list) -> dict:
    """entry -> name, for one acore_world template table.

    Looked up by id AFTER the quest rows are in hand rather than as ten more
    LEFT JOINs on the query above: a quest may name four creatures and six
    items, the same murloc shows up in half the family's logs, and joining
    would fetch each name once per row that mentions it. `table` is a literal
    from the one call site below and never touches the request.
    """
    if not entries:
        return {}
    holes = ", ".join(["%s"] * len(entries))
    # S608: `holes` is a run of placeholders sized by len(entries), and
    # `table` is one of three hard-coded literals from _fetch_questlog. Every
    # VALUE is still bound by the driver on the next line.
    cur.execute(
        f"SELECT entry, name FROM acore_world.{table} "  # noqa: S608
        f"WHERE entry IN ({holes})",
        tuple(entries),
    )
    return {int(row["entry"]): row["name"] for row in cur.fetchall()}


def _fetch_questlog(names=None) -> dict:
    """The family's quest logs, and enough of acore_world to read them.

    NOT from overseer_snapshot and, like /api/armory, deliberately not subject
    to its 60s freshness rule: a quest log is SAVED state, so it still answers
    "what was he working on" for somebody who logged out an hour ago - which
    is a good part of the reason to look.

    Names come from the roster table (or bonds via family.roster()), never
    from the request, so the roster clause is a fixed IN list of five with no
    user input in it.
    """
    names = family.roster() if names is None else names
    holes = ", ".join(["%s"] * len(names))
    statuses = ", ".join(["%s"] * len(questlog.IN_LOG))
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT name, level, class, online "  # noqa: S608
                f"FROM characters WHERE name IN ({holes})",
                tuple(names),
            )
            char_rows = list(cur.fetchall())
            cur.execute(_QUESTLOG_SQL % (holes, statuses),
                        (*names, *questlog.IN_LOG))
            quest_rows = list(cur.fetchall())
            # Turn-ins, counted in SQL rather than fetched as rows: this is
            # 160 rows across the five today and grows for the life of the
            # realm, and the only thing anything does with them is len().
            cur.execute(
                "SELECT c.name, COUNT(*) AS turned_in "  # noqa: S608
                "FROM characters c "
                "JOIN character_queststatus_rewarded r ON r.guid = c.guid "
                f"WHERE c.name IN ({holes}) GROUP BY c.guid, c.name",
                tuple(names),
            )
            rewarded_rows = list(cur.fetchall())
            # WHO HAS ALREADY TURNED IN what somebody else still holds
            # (tracker-5259177c): the board dims those portraits so "everyone else
            # did this one" is visible. Restricted to quests in a live log
            # by the subquery, so this stays a few dozen rows rather than
            # every turn-in the realm has ever recorded.
            cur.execute(
                "SELECT c.name, r.quest "  # noqa: S608
                "FROM characters c "
                "JOIN character_queststatus_rewarded r ON r.guid = c.guid "
                f"WHERE c.name IN ({holes}) AND r.quest IN ("
                "SELECT q.quest FROM character_queststatus q "
                "JOIN characters h ON h.guid = q.guid "
                f"WHERE h.name IN ({holes}) AND q.status IN ({statuses}))",
                (*names, *names, *questlog.IN_LOG),
            )
            done_rows = list(cur.fetchall())
            # WHO IS GROUPED WITH WHOM, from the same fresh snapshot window
            # /api/family reads: a helper is a party member who does not
            # hold the quest, and a party is a live fact, not a saved one.
            cur.execute(
                "SELECT guid, name, group_leader FROM overseer_snapshot "  # noqa: S608
                f"WHERE name IN ({holes}) "
                "AND updated_at > NOW() - INTERVAL 60 SECOND",
                tuple(names),
            )
            party_rows = list(cur.fetchall())
            # WHICH ids to look up is a decision about column spellings, and
            # RequiredNpcOrGo being negative for a gameobject is exactly the
            # kind of thing an adapter should not know. questlog owns it.
            wanted = questlog.objective_entries(quest_rows)
            lookups = {
                "creatures": _fetch_names(cur, "creature_template",
                                          wanted["creatures"]),
                "gameobjects": _fetch_names(cur, "gameobject_template",
                                            wanted["gameobjects"]),
                "items": _fetch_names(cur, "item_template", wanted["items"]),
            }
    finally:
        conn.close()
    return {"char_rows": char_rows, "quest_rows": quest_rows,
            "rewarded_rows": rewarded_rows, "names": lookups,
            "done_rows": done_rows, "party_rows": party_rows}


def _narrow_to_maps(column: str, maps) -> tuple:
    """(SQL, params) narrowing a read to `maps`, or ("", ()) for no narrowing.
    The SQL is placeholders only; the map ids are bound by the driver."""
    if maps is None:
        return "", ()
    ids = tuple(sorted({int(m) for m in maps}))
    if not ids:
        # IN () is not valid SQL; no map means no row can match.
        return " AND 1 = 0", ()
    return " AND %s IN (%s)" % (column, ", ".join(["%s"] * len(ids))), ids


def _fetch_family_runs(rd, names, holes, maps=None) -> list:
    """The family's own dungeon runs, newest first, or [] on a realm whose
    schema predates overseer_dungeon_run (error 1146).

    BY LEADER, IN THE SQL. overseer_dungeon_run has no family column, and
    with two families in one world an unfiltered read would put one family's
    runs in the other's chapter. `holes` is placeholders only, one per name.
    `maps`, when given, keeps only the runs on those dungeon maps (#2251).
    """
    on_maps, map_ids = _narrow_to_maps("map_id", maps)
    try:
        return rd.must(
            "SELECT id, leader_name, map_id, state, started_at, "  # noqa: S608
            "last_progress_at, ended_at, ended_reason "
            f"FROM overseer_dungeon_run WHERE leader_name IN ({holes}){on_maps} "
            "ORDER BY started_at DESC LIMIT 500",
            (*names, *map_ids),
        )
    except realmread.Gap as gap:
        if gap.code != realmread.MISSING_TABLE:
            raise
        log.info("overseer_dungeon_run absent; achievements run without it")
        return []


# The deaths a run card can use, and no others (#795): from the oldest run's
# start, on the runs' maps (achievements.death_scope). Unbounded, this read
# every death the family ever had, past the table's (character_name,
# created_at) key, and its LIMIT kept the OLDEST rows once a family passed it.
_CHRONICLE_DEATHS = (
    "SELECT character_name, map, zone, killer_name, killer_type, created_at "
    "FROM overseer_death WHERE character_name IN ({holes}) AND created_at >= %s "
    "AND map IN ({maps}) ORDER BY created_at ASC LIMIT 20000"
)


def _fetch_achievements(names=None, maps=None) -> dict:
    """What the family has done: runs, events, deaths, and the world rows
    that name what they gained.

    Not subject to the 60s freshness rule, for the same reason /api/armory is
    not: everything here already happened. overseer_dungeon_run ships in a
    later migration than overseer_event, so a realm whose schema predates it
    (error 1146) still gets its quests and levels - the runs are the bonus,
    not the condition, in the pattern bridge.py established for the digest.

    Names come from the roster table (one family at a time, see
    _achievements) or from bonds via family.roster(), never from the request.

    RUNS ARE THE FAMILY'S OWN, by leader (_fetch_family_runs).

    `maps`, when given, narrows the runs and the events to those maps: the
    clip scan's first-clear read (#2251). The Chronicle passes none.
    """
    names = family.roster() if names is None else list(names)
    holes = ", ".join(["%s"] * len(names))
    on_maps, map_ids = _narrow_to_maps("map", maps)
    with realmread.Session(_connect) as rd:
        run_rows = _fetch_family_runs(rd, names, holes, maps)
        # S608 on the three below: `holes` is a run of placeholders sized
        # by the roster, and every VALUE is bound by the driver. Deaths
        # come from overseer_death, the un-coalesced record, so the
        # hourly-bucketed death rows in overseer_event are skipped here.
        # THE SAME 1146 GUARD AS THE RUN TABLE ABOVE, AND FOR THE SAME
        # REASON, LEARNED THE HARD WAY IN PRODUCTION. These tables are
        # created by the in-world module, so a realm running an older
        # worldserver simply does not have all of them yet: the live
        # realm had `overseer_event` but no `overseer_death` on the day
        # this tab shipped, and an unguarded query turned the whole tab
        # into a 503 there while every other tab was fine. A world with
        # no death record has nothing to say about deaths, which is a
        # thinner page, not a broken one.
        event_rows = rd.rows(
            "SELECT character_name, kind, subject_id, subject_name, detail, "  # noqa: S608
            "level, map, zone, first_seen, last_seen, occurrences, "
            "item_guid, via, source FROM overseer_event "
            f"WHERE kind <> 'death' AND character_name IN ({holes}){on_maps} "
            "ORDER BY first_seen ASC LIMIT 20000",
            (*names, *map_ids),
            fallback="SELECT character_name, kind, subject_id, subject_name, detail, "  # noqa: S608
            "level, map, zone, first_seen, last_seen, occurrences "
            "FROM overseer_event "
            f"WHERE kind <> 'death' AND character_name IN ({holes}){on_maps} "
            "ORDER BY first_seen ASC LIMIT 20000",
            what="Chronicle event source fields",
        )
        since, maps = achievements.death_scope(run_rows)
        try:
            death_rows = [] if since is None else rd.must(
                _CHRONICLE_DEATHS.format(
                    holes=holes, maps=", ".join(["%s"] * len(maps))),
                (*names, since, *maps),
            )
        except realmread.Gap as gap:
            if gap.code != realmread.MISSING_TABLE:
                raise
            log.info("overseer_death absent; achievements run without deaths")
            death_rows = []
        # Which world rows to look up is a decision about event kinds and
        # dungeon boss lists; achievements owns it, the adapter just asks.
        quest_ids = achievements.wanted_quests(event_rows)
        quest_rows = []
        if quest_ids:
            qholes = ", ".join(["%s"] * len(quest_ids))
            quest_rows = rd.must(
                "SELECT ID, RewardItem1, RewardItem2, RewardItem3, RewardItem4, "  # noqa: S608
                "RewardAmount1, RewardAmount2, RewardAmount3, RewardAmount4, "
                "RewardChoiceItemID1, RewardChoiceItemID2, RewardChoiceItemID3, "
                "RewardChoiceItemID4, RewardChoiceItemID5, RewardChoiceItemID6 "
                f"FROM acore_world.quest_template WHERE ID IN ({qholes})",
                tuple(quest_ids),
            )
        quest_rewards = achievements.quest_rewards_from_rows(quest_rows)
        bosses = achievements.wanted_bosses(run_rows)
        drop_rows = []
        if bosses:
            bholes = ", ".join(["%s"] * len(bosses))
            drop_rows = rd.must(
                "SELECT c.entry AS creature, l.Item AS item "  # noqa: S608
                "FROM acore_world.creature_template c "
                "JOIN acore_world.creature_loot_template l ON l.Entry = c.lootid "
                "JOIN acore_world.item_template i ON i.entry = l.Item "
                f"WHERE c.entry IN ({bholes}) AND l.Reference = 0 "
                "AND i.Quality >= %s",
                (*bosses, achievements.SIGNATURE_QUALITY),
            )
        boss_drops = achievements.boss_drops_from_rows(drop_rows)
        entries = achievements.wanted_entries(event_rows, quest_rewards, boss_drops)
        items = {}
        if entries:
            iholes = ", ".join(["%s"] * len(entries))
            # READ WIDE ENOUGH FOR A TOOLTIP (tracker-62d60d99). This used to
            # select five columns, which is a name in a colour and
            # nothing a reader could act on; the Chronicle's gear names
            # now open the item's own lines in place, and those lines are
            # built from these columns rather than fetched from wowhead.
            # The list is bounded by achievements.wanted_entries, which is
            # already narrowed to the items these cards actually draw, so
            # the wider read is over the same handful of rows.
            item_rows = rd.must(
                f"SELECT it.entry, {_ITEM_TEMPLATE_COLUMNS} "  # noqa: S608
                "FROM acore_world.item_template it "
                f"WHERE it.entry IN ({iholes})",
                tuple(entries),
            )
            items = {int(r["entry"]): r for r in item_rows}
        db_now = rd.db_now()
    return {"run_rows": run_rows, "event_rows": event_rows, "death_rows": death_rows,
            "items": items, "icons": ITEMS.icons, "book": ITEMS,
            "boss_drops": boss_drops,
            "quest_rewards": quest_rewards, "roster": names, "now": db_now}


LOOT_EVENT_LIMIT = 2000


def _fetch_loot() -> dict:
    """Every notable item the families' guilds looted, handed over or put on
    (tracker-0bb456fa), as rows for lootstory.build_loot.

    NO NAMES FROM THE ROSTER HERE, AND THAT IS DELIBERATE. The module decides
    who these rows are about when it writes them: members of the guilds roster
    characters belong to, which is a wider set than the roster. Filtering by
    roster names here would drop exactly the guild members the record exists
    to include. The guild name rides along from guild_member so the page can
    say which guild a story belongs to.

    THE COLUMNS ARRIVE IN A LATER MIGRATION than the table. A realm that has
    not applied 2026_09_22_00_overseer_event_item_story (error 1054) still
    gets its equips, joined by entry instead of by guid, and a realm with no
    event table at all (1146) gets an empty list.
    """
    with realmread.Session(_connect) as rd:
        base = (
            "SELECT e.id, e.character_name, e.kind, e.subject_id, e.subject_name, "
            "e.subject_quality, e.detail, e.map, e.zone, e.first_seen, e.last_seen, "
            "{story}g.name AS guild "
            "FROM overseer_event e "
            "LEFT JOIN characters c ON c.name = e.character_name "
            "LEFT JOIN guild_member gm ON gm.guid = c.guid "
            "LEFT JOIN guild g ON g.guildid = gm.guildid "
            "WHERE e.kind IN ('item_loot', 'item_given', 'item_equip') "
            "AND e.subject_quality >= %s "
            "AND e.last_seen >= NOW() - INTERVAL 14 DAY "
            f"ORDER BY e.last_seen DESC LIMIT {LOOT_EVENT_LIMIT}"
        )
        rows = rd.rows(
            base.format(story="e.item_guid, e.counterpart, e.via, e.source, "),
            (lootstory.NOTABLE_QUALITY,),
            fallback=base.format(story=""),
            what="the loot story",
        )
        council_rows = rd.rows(
            _LOOT_COUNCIL_SQL % 14, what="the loot council")
        entries = sorted(set(lootstory.wanted_entries(rows)) | {
            int(r["item_entry"]) for r in council_rows if r.get("item_entry")})
        items = {}
        if entries:
            iholes = ", ".join(["%s"] * len(entries))
            item_rows = rd.must(
                f"SELECT it.entry, {_ITEM_TEMPLATE_COLUMNS} "  # noqa: S608
                "FROM acore_world.item_template it "
                f"WHERE it.entry IN ({iholes})",
                tuple(entries),
            )
            items = {int(r["entry"]): r for r in item_rows}
        keys = lootstory.clip_keys(rows)
        clip_rows = (rd.rows(
            _LOOT_CLIPS_SQL.format(holes=", ".join(["%s"] * len(keys))),  # noqa: S608 - placeholders from a COUNT, values bound
            tuple(keys), what="the loot clips") if keys else [])
    return {"rows": rows, "items": items, "icons": ITEMS.icons, "book": ITEMS,
            "council_rows": council_rows,
            "clips": {r["event_key"]: r for r in clip_rows}}


def loot_read(
    ctx=None,
    *,
    limit: int | None = lootstory.STORY_LIMIT,
    include_council: bool = False,
) -> dict:
    """The notable loot stories /api/loot and /api/v3/loot share.

    One public read seam over _fetch_loot and lootstory.build_loot so no
    query or sentence is copied. The council board is attached only when
    the legacy /api/loot route asks for it.
    """
    fetched = _fetch_loot()
    council = fetched.get("council_rows") or []
    payload = lootstory.build_loot(
        fetched["rows"], ZONE_NAMES,
        items=fetched["items"], icons=fetched["icons"], book=fetched["book"],
        limit=limit,
        council=lootcouncil.by_item_guid(council),
        clips=fetched.get("clips"))
    payload["source_rows"] = len(fetched["rows"])
    payload["source_limit"] = LOOT_EVENT_LIMIT
    if include_council:
        payload["council"] = lootcouncil.board(council)
    return payload


# THE LOOT COUNCIL'S ROWS (#194), newest first, for the Chronicle and Bags.
# mod-overseer writes them (its #642); the bridge answers them. A realm that
# has not applied the table (1146) reads as no rows through the reader's rows().
_LOOT_COUNCIL_SQL = (
    "SELECT council_key, kind, family, source, item_entry, item_name, "
    "item_quality, status, recipient, reason, decided_by, given_to, item_guid, "
    "outcome, opened_at, decided_at, given_at FROM overseer_loot_council "
    "WHERE opened_at >= NOW() - INTERVAL %d DAY "
    "ORDER BY opened_at DESC LIMIT 200"
)


def _fetch_loot_council_view() -> dict:
    """lootcouncil.view over the last day's council rows; never raises.

    One strip at the foot of the Bags tab, like the guild hand-overs, so a
    failed read is an empty strip rather than a 503 for the bags.
    """
    try:
        with realmread.Session(_connect) as rd:
            rows = rd.rows(_LOOT_COUNCIL_SQL % 1, what="the loot council")
        return lootcouncil.view(rows)
    except Exception:
        log.exception("loot council read failed; the Bags tab runs without it")
        return lootcouncil.view([])


# --- the Family view's needs, handovers and bonds (tracker-f9005601) ------------
#
# WHERE THIS SITS AND WHY. Below every other fetch and above
# _ensure_stream_store, which puts it inside the Armory's fetch window and
# outside the Wealth one - and that is the constraint, not a preference. The
# Wealth suite reads `# --- the Wealth and Bags view` to
# `# Everything a tooltip draws` as that view's SQL and asserts the inventory
# query is NOT bounded by slot; the durability read below is bounded by slot,
# because a paper doll is exactly what it wants. Dropping it in there would
# fail an assertion about a query it has nothing to do with.
#
# SIX READS, ON A THIRTY SECOND POLL. Every one of them is SAVED state - bags,
# durability and money are written on the core's own player-save timer, and
# the give rows and thoughts are written by the bridge - so none of it can
# change faster than the cadence, and putting any of it on /api/family's 5s
# poll would re-fetch an identical answer six times per actual change.
#
# Names come from bonds via family.roster(), never from the request, so every
# IN list here is a fixed five with no user input in it.
def _fetch_needs(names=None) -> dict:
    """The bags, gear, purse, trades, give attempts and thoughts of the five.

    Fetches rows and does nothing else (tracker-f9005601). Which slot is a bag,
    which skill is a profession, which thought was said out loud, what counts
    as "no room" and when the family has given up are all decisions, and every
    one of them lives in needs.py where the stdlib suite can reach it.

    `names` is the family the roster table resolved; never from the request.
    """
    names = family.roster() if names is None else names
    holes = ", ".join(["%s"] * len(names))
    conn = _connect()
    try:
        with conn.cursor() as cur:
            # S608 on all of these: `holes` is a run of "%s" placeholders
            # whose only input is the LENGTH of family.roster() - a constant
            # five, from bonds. Every VALUE is still bound by the driver, and
            # this endpoint takes no parameters at all.
            cur.execute(
                "SELECT c.name, c.money FROM characters c "  # noqa: S608
                f"WHERE c.name IN ({holes})",
                tuple(names),
            )
            char_rows = list(cur.fetchall())
            # The same unbounded inventory read /api/wealth makes, with the
            # same column list, so the two views cannot come to different
            # answers about how full a bag is. Unbounded because which
            # (bag, slot) pair is a bag, the backpack or the bank is
            # wealth.split_inventory's judgement to make.
            cur.execute(
                "SELECT c.name, ci.bag, ci.slot, ci.item AS item_guid, "  # noqa: S608
                "ii.itemEntry AS entry, ii.count, "
                f"{_WEALTH_ITEM_COLUMNS} "
                "FROM characters c "
                "JOIN character_inventory ci ON ci.guid = c.guid "
                "JOIN item_instance ii ON ii.guid = ci.item "
                "LEFT JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
                f"WHERE c.name IN ({holes})",
                tuple(names),
            )
            inventory_rows = list(cur.fetchall())
            # DURABILITY, off the worn slots only. Bounded by
            # len(armory.EQUIPPED_SLOTS) for the same reason /api/armory is:
            # the bound and the paper doll must come from one list, and a 19
            # typed here would silently drop a slot the day that list grows.
            # LEFT, so a custom item still occupies its slot; MaxDurability of
            # 0 is an item that cannot break, which needs.py tells apart from
            # one that is broken.
            cur.execute(
                "SELECT c.name, ci.slot, ii.durability, "  # noqa: S608
                "it.MaxDurability AS max_durability "
                "FROM characters c "
                "JOIN character_inventory ci ON ci.guid = c.guid "
                "AND ci.bag = 0 AND ci.slot < %s "
                "JOIN item_instance ii ON ii.guid = ci.item "
                "LEFT JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
                f"WHERE c.name IN ({holes})",
                (len(armory.EQUIPPED_SLOTS), *names),
            )
            equipment_rows = list(cur.fetchall())
            # EVERY skill row, unfiltered. character_skills also holds
            # languages, Defence and every weapon skill, and which of them is
            # a profession is needs.held_skills' decision - an IN list of ids
            # built here would be that decision in SQL nothing tests.
            cur.execute(
                "SELECT c.name, k.skill, k.value "  # noqa: S608
                "FROM characters c JOIN character_skills k ON k.guid = c.guid "
                f"WHERE c.name IN ({holes})",
                tuple(names),
            )
            skill_rows = list(cur.fetchall())
            # The give commands the bridge has already tried, and how the
            # world answered. GUARDED: a world whose image predates the give
            # machinery has refused nothing, so a missing table or column is
            # an empty list rather than a 503 that takes the whole view down -
            # the same treatment _fetch_achievements gives overseer_dungeon_run.
            try:
                cur.execute(
                    "SELECT target_name, target_arg, status, detail "
                    "FROM overseer_command WHERE kind = 'give' "
                    "AND created_at > NOW() - INTERVAL %s HOUR",
                    (needs.HISTORY_HOURS,),
                )
                give_rows = list(cur.fetchall())
            except pymysql.err.MySQLError as exc:
                if exc.args and exc.args[0] in (1054, 1146):
                    log.info("overseer_command give rows absent; needs runs without them")
                    give_rows = []
                else:
                    raise
            # NEWEST FIRST, and one read for two jobs: the quotation box on a
            # card wants the last thing somebody SAID, and the bonds count the
            # `reflection` rows underneath. Sieving them apart is needs.py's
            # decision; ORDER BY id DESC then a LIMIT is the same window shape
            # bridge._fetch_reflections uses, and for the same reason - a
            # plain ASC LIMIT would pin the window to the oldest rows in the
            # table and never move.
            try:
                cur.execute(
                    "SELECT character_name, source, text "  # noqa: S608
                    "FROM overseer_thought "
                    f"WHERE character_name IN ({holes}) "
                    "AND created_at > NOW() - INTERVAL %s HOUR "
                    "ORDER BY id DESC LIMIT %s",
                    (*names, needs.HISTORY_HOURS, needs.HISTORY_MAX),
                )
                thought_rows = list(cur.fetchall())
            except pymysql.err.MySQLError as exc:
                if exc.args and exc.args[0] in (1054, 1146):
                    log.info("overseer_thought absent; needs runs without bonds history")
                    thought_rows = []
                else:
                    raise
    finally:
        conn.close()
    return {"char_rows": char_rows, "inventory_rows": inventory_rows,
            "equipment_rows": equipment_rows, "skill_rows": skill_rows,
            "give_rows": give_rows, "thought_rows": thought_rows}


def _ensure_stream_store() -> None:
    """The table the map and the Windows agent meet in.

    CREATE TABLE IF NOT EXISTS is a no-op on an EXISTING table - every word of
    it, including columns - so the ALTERs are computed from the live shape by
    stream.stream_migrations rather than hoped for. That is the overseer_goal
    kind-ENUM lesson, which was silently dead in production while CI stayed
    green because CI's database is always fresh.
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            "CREATE TABLE IF NOT EXISTS overseer_stream ("
            " `character` VARCHAR(24) NOT NULL PRIMARY KEY,"
            " mode VARCHAR(16) NOT NULL DEFAULT 'cam',"
            " state VARCHAR(16) NOT NULL DEFAULT 'requested',"
            " detail TEXT NULL,"
            " delivery VARCHAR(16) NULL,"
            " last_seen TIMESTAMP NULL DEFAULT NULL,"
            " requested_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,"
            " updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP"
            "   ON UPDATE CURRENT_TIMESTAMP"
            ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"
        )
        cur.execute(
            "SELECT COLUMN_NAME FROM information_schema.COLUMNS "
            "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = 'overseer_stream'"
        )
        have = [r["COLUMN_NAME"] for r in cur.fetchall()]
        for sql in stream.stream_migrations(have):
            log.info("stream: migrating - %s", sql)
            cur.execute(sql)


_watch_state_missing = False


def _read_watch_state() -> dict | None:
    """The module's confirmed per-camera watch row, or None.

    The writer is `quadseven/mod-overseer` at the pinned AC_OVERSEER_SHA, not
    this repo (see director.WATCH_STATE_TABLE for the exact source locations).
    Until it publishes a row there is no confirmed viewpoint, so this returns
    None and the card does not claim one. A missing table (1146) is that same
    state, logged once, not a 503: the site must keep serving the order.
    """
    global _watch_state_missing
    try:
        with _connect() as conn, conn.cursor() as cur:
            cur.execute(director.WATCH_STATE_SQL, (director.WATCHER_NAME,))
            return cur.fetchone()
    except pymysql.err.MySQLError as exc:
        if exc.args and exc.args[0] == 1146:
            if not _watch_state_missing:
                _watch_state_missing = True
                log.warning(
                    "spectate: %s is not created yet; no confirmed watch state",
                    director.WATCH_STATE_TABLE,
                )
            return None
        log.exception("spectate: the confirmed watch state could not be read")
        return None


def _spectate_card(row: dict | None, watch: dict | None = None) -> dict:
    """The /api/spectate state for `row` and the module's confirmed watch row.

    The row's note and the Watcher's live position are not passed here: they
    are intent, not proof. Only the module's `attached` row makes the card say
    the camera is watching. With no row (`watch` None after the read) the state
    is explicit that the viewpoint is not confirmed.
    """
    if watch is None:
        watch = _read_watch_state()
    return director.spectate_state(row, watch)


def _read_watch_order() -> dict | None:
    """The Watcher's one order row, or None. A missing `overseer_watch`
    (1146) is None too: the bridge creates it at start-up, never the site."""
    try:
        with _connect() as conn, conn.cursor() as cur:
            cur.execute(director.READ_SQL)
            return cur.fetchone()
    except pymysql.err.MySQLError as exc:
        if exc.args and exc.args[0] == 1146:
            log.warning("director: overseer_watch is not created yet; no order")
            return None
        raise


# --- the guild hand-overs on the Bags tab (#174) ---------------------------
# The rows the bridge's guild route pass wrote, newest first, and the item
# names their guids point at. Outside the Wealth and Armory fetch windows on
# purpose: both suites read those windows as their own contract. What each
# row SAYS is guildroute.view's, where the suite can reach it.
GUILD_ROUTE_HOURS = 24
GUILD_ROUTE_ROWS = 20


def _fetch_guild_routes() -> dict:
    """guildroute.view over the recent hand-over rows; never raises.

    A read that fails is an empty list rather than a 503, because this is one
    strip at the foot of the Bags tab and must not take the bags down with it.
    """
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT target_name, target_arg, kind, command, status, "
                    "detail, source FROM overseer_command "
                    "WHERE source LIKE %s "
                    "AND created_at > NOW() - INTERVAL %s HOUR "
                    # ORDERED BY THE TIME, NOT THE ID, though both say
                    # newest first. On a realm with no index led by
                    # `source`, and fewer matches in the window than the
                    # LIMIT, `ORDER BY id` walks the primary key back
                    # through the whole table (about 15 s at 800k commands,
                    # and the Economy page waited on it); `created_at`
                    # keeps the read inside the window's own index.
                    "ORDER BY created_at DESC, id DESC LIMIT %s",
                    (guildroute.SOURCE + ":%", GUILD_ROUTE_HOURS, GUILD_ROUTE_ROWS),
                )
                rows = list(cur.fetchall())
                guids = sorted({g for g in map(guildroute.guid_of,
                                               (r["command"] for r in rows)) if g})
                names = {}
                if guids:
                    holes = ", ".join(["%s"] * len(guids))
                    cur.execute(
                        "SELECT ii.guid, it.name FROM item_instance ii "  # noqa: S608
                        "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
                        f"WHERE ii.guid IN ({holes})",
                        tuple(guids),
                    )
                    names = {int(r["guid"]): r["name"] for r in cur.fetchall()}
        finally:
            conn.close()
    except Exception:
        log.exception("guild route rows unreadable; the Bags tab shows none")
        return guildroute.view([])
    return guildroute.view(rows, names)


# --- Jev's record on the Decree (#95) ---------------------------------------
# The bridge's comparison rows, newest first, over a window long enough to
# show an agree rate. What each row SAYS is jevview.view's.
JEV_VIEW_DAYS = 7
JEV_VIEW_ROWS = 2000


def _fetch_jev_view() -> dict:
    """jevview.view over the recent overseer_jev_judgment rows; never raises.

    A read that fails (no table yet on a realm that never ran the bridge, a
    world that is down) is an empty card, because this is one card on the
    Decree and must not take the console down with it.
    """
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                # `facts` arrives with the bridge's start-up (#216); a record
                # read before that has none, and the card simply omits it.
                for columns in ("acted, facts, backend, latency_ms", "acted, facts", "acted"):
                    try:
                        cur.execute(
                            "SELECT kind, subject, item_name, heuristic, jev, "  # noqa: S608 - the column list is one of three fixed strings; every value is bound
                            "confidence, agree, status, mode, " + columns + " "
                            "FROM overseer_jev_judgment "
                            "WHERE created_at > NOW() - INTERVAL %s DAY "
                            "ORDER BY id DESC LIMIT %s",
                            (JEV_VIEW_DAYS, JEV_VIEW_ROWS),
                        )
                    except pymysql.err.OperationalError as exc:
                        if exc.args and exc.args[0] == 1054:
                            continue
                        raise
                    break
                rows = list(cur.fetchall())
                openai = _fetch_jev_openai(cur)
        finally:
            conn.close()
    except Exception:
        log.exception("jev record unreadable; the Decree shows none")
        return jevview.view([])
    return jevview.view(rows, openai=openai)


def _fetch_jev_openai(cur) -> list:
    """The OpenAI backend's per-kind report as lines, or none where it has never
    run (no spend table yet); the card is one card and never fails for it."""
    try:
        report = jev_openai.fetch_report(
            cur, os.environ, db_errors=(pymysql.err.MySQLError,))
    except Exception:
        return []
    return [jev_openai.summary_line(k, v) for k, v in report.items()]


# --- the Council and the Eye (tracker-f9005601) -----------------------------------
#
# TWO FETCHES AND NO JUDGEMENT. Both hand their rows straight to a pure module
# (council.build_council, eye.build_eye) and neither decides anything: not the
# order of a transcript, not whether a family is high enough for a dungeon,
# not whether a tier is real. That is the seam rule this whole directory is
# built on, and these two views are the ones most tempting to break it - a
# transcript wants sorting and a rollup wants counting, and both look like
# nothing until the page and the module disagree about the family.
#
# THEY SIT HERE, between the stream store and the current-goal banner, because
# every other fetch window in this file is claimed by a suite that slices it
# by name. The names are not repeated in this comment on purpose: the slices
# are taken with a string index, so a comment that spells a boundary out
# BECOMES that boundary, and the first draft of this block moved the Wealth
# suite's window up here by saying where it started.
#
# EVERY OVERSEER TABLE GOES THROUGH THE REALM READER'S rows() (realmread.py):
# tracker-ad69e9f0 turned a whole tab into a 503 on the live realm over one
# unguarded read of a table that world does not have.

# Nobody reads a transcript longer than this, and a council is a handful of
# lines. Enough to hold the last sitting several times over, so the module can
# find the sitting boundary rather than being handed a truncated one.
_COUNCIL_LINES = 60
# Who is in which family, and what the leader's job reads. The thinner read is
# a realm whose roster predates the job and campaign columns: the families
# still split, and a dungeon decision says its state could not be read.
_COUNCIL_FAMILIES = (
    "SELECT name, family, enabled, `lead`, job, dungeon_runs_wanted, "
    "dungeon_runs_done FROM overseer_roster"
)
_COUNCIL_FAMILIES_THIN = "SELECT name, family, enabled, `lead` FROM overseer_roster"


def _fetch_council() -> dict:
    """Everything the Council view reads, in one connection.

    Names come from overseer_roster (both families) and fall back to bonds
    via family.roster(), never from the request, so every roster clause is a
    fixed IN list with no user input in it.

    Not subject to the 60s snapshot freshness rule and deliberately so: a
    council is a thing that HAPPENED, and it is still worth reading an hour
    after everybody logged out.

    THE ROSTER IS READ FIRST because it answers two questions the view could
    not ask before: who is in each family (the Horde five have no persona in
    bonds, so bonds alone never shows them), and what the family leader's job
    column reads, which is how a dungeon decision is checked for being in
    effect rather than only announced.
    """
    with realmread.Session(_connect) as rd:
        roster_rows = rd.rows(_COUNCIL_FAMILIES, (),
                              fallback=_COUNCIL_FAMILIES_THIN, what="overseer_roster")
        names = sorted({str(r["name"]) for r in roster_rows}
                       | set(family.roster()))
        holes = ", ".join(["%s"] * len(names))
        # S608: `holes` is a run of placeholders sized by the roster, and
        # every VALUE is bound by the driver on the line below.
        thought_rows = rd.rows(
            "SELECT id, character_name, text, created_at "  # noqa: S608
            "FROM overseer_thought "
            f"WHERE source = %s AND character_name IN ({holes}) "
            f"ORDER BY id DESC LIMIT {_COUNCIL_LINES}",
            (council.COUNCIL_SOURCE, *names), what="overseer_thought")
        goal_rows = rd.rows(
            "SELECT character_name, kind, skill_name, target, status, "
            "quest_id, created_at FROM overseer_goal "
            "ORDER BY created_at DESC LIMIT 200",
            (), what="overseer_goal")
        # SAVED levels, not the snapshot's. The gate on a dungeon has to
        # answer "are they high enough" for a family who logged out ten
        # minutes ago, and a snapshot swept clean would report every
        # member at level 0 and every door shut.
        level_rows = rd.rows(
            f"SELECT name, level, race FROM characters WHERE name IN ({holes})",  # noqa: S608
            tuple(names), what="characters")
        wanted = {int(r["quest_id"]) for r in goal_rows
                  if int(r.get("quest_id") or 0)}
        quest_titles = {}
        if wanted:
            qholes = ", ".join(["%s"] * len(wanted))
            title_rows = rd.must(
                "SELECT ID, LogTitle FROM acore_world.quest_template "  # noqa: S608
                f"WHERE ID IN ({qholes})",
                tuple(sorted(wanted)),
            )
            quest_titles = {int(r["ID"]): r["LogTitle"]
                            for r in title_rows}
        db_now = rd.db_now()
    return {"thought_rows": thought_rows, "goal_rows": goal_rows,
            "level_rows": level_rows, "quest_titles": quest_titles,
            "roster_rows": roster_rows, "now": db_now,
            "thought_limit": _COUNCIL_LINES}


def council_read() -> dict:
    """Every family's sitting and consensus, with the source cap said.

    The public seam a transcript read composes: the same fetch and the
    same council judgement /api/council serves, without the Chronicle
    cards or the prospects a sitting page never draws. The thought
    read's rows, cap and whether it arrived at that cap ride along, so
    a caller can name earlier lines unknown rather than absent.
    """
    rows = _fetch_council()
    limit = rows.get("thought_limit") or _COUNCIL_LINES
    at_limit = len(rows["thought_rows"]) >= limit
    # No db_now: naive UTC, exactly as build_council stands in for it.
    now = rows["now"] or datetime.now(timezone.utc).replace(tzinfo=None)
    return {
        "families": [
            council.family_sitting(
                fam, names, rows["thought_rows"], rows["goal_rows"],
                rows["level_rows"], rows["quest_titles"],
                rows["roster_rows"], now, thought_at_limit=at_limit)
            for fam, names in council.families_of(rows["roster_rows"])],
        "source_rows": len(rows["thought_rows"]),
        "source_limit": limit,
        "source_at_limit": at_limit}


# THE CHRONICLE RUN CARDS FOR THE COUNCIL (#2051). The council reads one
# thing off the Chronicle: what the family has watched drop on each map
# (council._drop_items_seen). Building the whole Chronicle for that read up to
# 20,000 event and 20,000 death rows and cost about 4.7 s of Python in the pod
# on every poll. The cards are history: a run that ended, a drop that was
# looted. They only ever gain a row, and the council shows them as what the
# family knows drops here, so a card up to this old changes no order the
# console gives. A build in flight is shared by every caller (readcache).
COUNCIL_CARDS_SECONDS = 30.0
COUNCIL_CARDS = readcache.ReadCache(COUNCIL_CARDS_SECONDS)


def _cards_for_council() -> list:
    """The Chronicle cards, built at most once per COUNCIL_CARDS_SECONDS."""
    return COUNCIL_CARDS.get(
        "council-cards",
        lambda: achievements.build_achievements(**_fetch_achievements())["cards"],
    )


def _fetch_eye(rd: realmread.Reader | None = None) -> dict:
    """The four counts the rollup is built from.

    THE GUILD COUNT IS A REAL READ. The Eye reports no guild because the guild
    table was counted and had nothing in it, not because somebody remembered
    that no guild had been made - and the day one exists that tier turns on
    with no change to this file or to eye.py.
    """
    # EVERY FAMILY, not bonds' one: the FAMILY tier read "One family" over
    # Grug's five while the Horde five were saved beside them.
    groups = FAMILIES.families().items()
    family_of = {n: key for key, group in groups for n in group}
    names = list(family_of)
    holes = ", ".join(["%s"] * len(names))
    reader_cm = (
        contextlib.nullcontext(rd) if rd is not None else realmread.Session(_connect)
    )
    with reader_cm as reader:
        # Same 60s freshness rule as /api/map: the two surfaces must not
        # disagree about who is in the world.
        snapshot_rows = reader.rows(
            "SELECT name, is_bot, group_leader FROM overseer_snapshot "
            "WHERE updated_at > NOW() - INTERVAL 60 SECOND",
            (), what="overseer_snapshot")
        family_rows = reader.rows(
            f"SELECT name FROM characters WHERE name IN ({holes})",  # noqa: S608
            tuple(names), what="characters")
        realm_rows = reader.rows(
            "SELECT COUNT(*) AS characters FROM characters",
            (), what="characters")
        guild_rows = reader.rows(
            "SELECT COUNT(*) AS guilds FROM guild",
            (), what="guild")
        db_now = reader.db_now()
    for row in family_rows:
        row["family"] = family_of.get(row["name"], "")
    return {"snapshot_rows": snapshot_rows, "family_rows": family_rows,
            "realm_rows": realm_rows, "guild_rows": guild_rows, "now": db_now}


def map_read() -> dict:
    """Every fresh snapshot row as placed dots, as one public read.

    The route and the v3 map share this read, so the snapshot window,
    geometry, placement kinds and named unplaced members are decided
    once and no caller reaches into a private handler or copies a query.
    """
    return build_payload(_fetch_rows(), GEO)


def eye_reading(rd: realmread.Reader | None = None) -> dict:
    """The eye's rollup, for a read that composes it in process (apiv3).

    The tiers and the strip /api/eye serves, without that route's watch
    tiles: a composed page asks what the realm is, not whose picture moved.
    Public, so no handler reads a private name off this module.
    """
    return eye.build_eye(**_fetch_eye(rd=rd))


# --- what the guild still needs before it can raid (tracker-ef047d93) --------------
#
# TEN READS, NONE OF THEM PER GOAL AND NONE OF THEM WHOLE-WORLD. This view
# crosses a roster against a plan, and the shape that kills it is a query per
# reagent: twenty-seven items times three source tables is eighty round trips
# on an endpoint with no auth in front of it. Every read below is bound either
# to the roster or to the entry list `raidgoals.plan_item_names` produced, and
# nothing in raidgoals.py goes back to the database.
#
# THE ENTRY LIST IS THE MODULE'S AND NOT THIS FILE'S, exactly as the dungeon
# plan's map list is. The plan is written in item NAMES (raidgoals says why at
# length), so the names are bound first, the realm hands back the entries it
# actually has, and the three source reads bind those. A name this realm does
# not carry simply produces no entry, and the page reports it by name rather
# than counting it as zero.
#
# GUARDED FOR BOTH 1146 AND 1054 like every other read in this file. Two of
# these tables are ones nothing else here has ever read - `trainer_spell` and
# `gameobject_loot_template` - so they are exactly the shape of risk tracker-ad69e9f0
# and tracker-fe6d9b7e were: the two realms this image serves run different
# worldserver builds, and a missing table must thin this view rather than 503
# a tab that has nothing to do with it.
#
# WHO IS IN THE GUILD, WHICH IS THE WHOLE POINT OF ASKING. The goals are per
# member of the guild and there is no guild yet, so this reads the members of
# whichever guild the FAMILY are in rather than every guild on the realm: the
# random population has guilds of its own, and counting those would be a raid
# group nobody is in. An empty result is "no guild", and raidgoals falls back
# to the family and says on the page that it did.
# EVERY GUILD THE ROSTER TOUCHES, AND THE CLASS OF EVERY MEMBER IN IT. The
# lineup is a selection by ROLE, so unlike the raid-goal read above this one
# cannot stop at names and levels - a roster without classes cannot be told
# which five make a group that can hold a dungeon up.
#
# BY GUILD ID AND NOT BY GUILD NAME. Two families mean two guilds, and naming
# them here would put a deployment's own words in the server. The subquery is
# the same one the raid-goal read uses: whichever guilds the roster is in.
LINEUP_GUILD = (
    "SELECT g.guildid, g.name AS guild_name, c.name, c.class AS class_id, "
    "       c.level, c.race, " + raidroles.TALENTS_COLUMN + " "
    "FROM characters c "
    "JOIN guild_member gm ON gm.guid = c.guid "
    "JOIN guild g ON g.guildid = gm.guildid "
    "WHERE g.guildid IN (SELECT gm2.guildid FROM guild_member gm2 "
    "JOIN characters c2 ON c2.guid = gm2.guid WHERE c2.name IN ({holes}))"
)

_RAID_GUILD = (
    "SELECT c.name, c.level, c.class AS class_id, c.race, "
    "       g.name AS guild_name, g.guildid, " + raidroles.TALENTS_COLUMN + " "
    "FROM characters c "
    "JOIN guild_member gm ON gm.guid = c.guid "
    "JOIN guild g ON g.guildid = gm.guildid "
    "WHERE g.guildid IN (SELECT gm2.guildid FROM guild_member gm2 "
    "JOIN characters c2 ON c2.guid = gm2.guid WHERE c2.name IN ({holes}))"
)
# BY NAME, AND THAT IS THE DESIGN RATHER THAN A SHORTCUT. raidgoals.py carries
# a hand-written plan it cannot check against this realm, so the plan names
# items and the realm resolves them: a wrong entry id would be a silent lie,
# and a wrong name is a row that does not come back and a sentence that says
# which name failed.
_RAID_ITEMS = (
    "SELECT entry, name AS item_name, Quality AS quality, "
    "ItemLevel AS item_level FROM acore_world.item_template "
    "WHERE name IN ({holes})"
)
# THE SKILL A RECIPE NEEDS IS MEASURABLE AND THE REAGENTS ARE NOT, which is
# the split this whole view is built around. bag_economy.py proved this join
# against this realm: the item that TEACHES a craft carries the craft's spell
# in `spellid_2` and the rank it needs in `RequiredSkillRank`, right there on
# its own row.
#
# `rank` IS RESERVED IN MySQL 8, so the alias is `skill_rank`. Selecting it as
# `rank` is a syntax error rather than a wrong answer, which is the better of
# the two failures but would still have taken the tab down on a realm running
# a newer server than the one it was written on.
_RAID_RECIPES = (
    "SELECT entry, name AS item_name, spellid_2 AS teaches, "
    "RequiredSkill AS skill, RequiredSkillRank AS skill_rank "
    "FROM acore_world.item_template WHERE spellid_2 IN ({holes})"
)
# The other place a rank is stated: a craft taught by a trainer has no recipe
# item to carry it. Either, both or neither may answer for a given craft, and
# raidgoals treats neither answering as an ABSENT rank rather than a zero,
# because zero reads as "anybody can make it".
_RAID_TRAINER = (
    "SELECT SpellId AS spell, ReqSkillRank AS skill_rank "
    "FROM acore_world.trainer_spell WHERE SpellId IN ({holes})"
)
# `map` and `online` are the readiness card's "where": the raid's door is on
# Eastern Kingdoms, and only a character in the world can be put in a raid.
_RAID_CHARS = (
    "SELECT name, level, class, race, map, online FROM characters "
    "WHERE name IN ({holes})"
)
# WHO HOLDS THE ATTUNEMENT SHORTCUT. Both quest rows the core carries under
# that title are bound, and the list is raidready's own so the two cannot
# drift apart.
_RAID_ATTUNED = (
    "SELECT DISTINCT c.name FROM characters c "
    "JOIN character_queststatus_rewarded q ON q.guid = c.guid "
    "WHERE c.name IN ({holes}) AND q.quest IN ({quests})"
)
# WHO HOLDS THE ATTUNEMENT QUEST IN THEIR LOG, and in which state, for the
# attunement path (raidrun.attunement). The same two quest rows.
_RAID_ATTUNE_LOG = (
    "SELECT c.name, q.status FROM characters c "
    "JOIN character_queststatus q ON q.guid = c.guid "
    "WHERE c.name IN ({holes}) AND q.quest IN ({quests})"
)
# THE LOWEST LEVEL THE INSTANCE ADMITS, from its own access row rather than a
# number remembered here. No row is None, and the page then says nothing about
# a level gate rather than inventing one.
_RAID_ACCESS = (
    "SELECT min_level FROM acore_world.dungeon_access_template "
    "WHERE map_id = %s ORDER BY difficulty LIMIT 1"
)
# WHICH CRAFTS ARE ACTUALLY LEARNED, bound to the plan's own spells. Unbounded
# this is every spell every character knows, which is thousands of rows to
# answer a question about eight.
_RAID_SPELLS = (
    "SELECT c.name, s.spell FROM characters c "
    "JOIN character_spell s ON s.guid = c.guid "
    "WHERE c.name IN ({holes}) AND s.spell IN ({spells})"
)
# THE BAGS TAB'S OWN READ, COLUMN FOR COLUMN, because bank.members_from_rows
# is what places a stack into bags or bank and it reads exactly these keys. A
# thinner read here would mean a second answer to "where is that stack", free
# to disagree with the Bags tab about the same stack on the same evening.
#
# UNFILTERED BY SLOT ON PURPOSE: the placement is a two-pass job over
# container guids, so the bag rows have to arrive with the items in them.
_RAID_HOLDINGS = (
    "SELECT c.name AS holder, c.level, ii.guid AS item_guid, ii.count, "
    "it.name, it.Quality AS quality, it.SellPrice AS sell_price, "
    "it.RequiredLevel AS required_level, it.bonding, it.class AS item_class, "
    "it.ContainerSlots AS container_slots, ci.bag, ci.slot "
    "FROM character_inventory ci "
    "JOIN characters c ON c.guid = ci.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE c.name IN ({holes})"
)
# THE ONE MEASURED HALF OF THE RESISTANCE GOAL. `fire_res` is a column on
# item_template and the paper doll is bag 0 below the first bag position, so
# what somebody is actually wearing sums straight out of this. No other
# resistance is selected: the page asks about Molten Core, which is a fire
# raid, and five unread columns would invite the five sentences this view has
# not earned.
# The stat columns and entry ride along (raidgear.WORN_SQL, #542): seats and
# the readiness gate are pre-raid readiness by gearscore, not item level.
_RAID_WORN = raidgear.WORN_SQL


def _list_items(rd) -> dict:
    """item_template rows for every item any spec's lists name, by entry.

    The ids come from the committed lists in data/bis, never from a request.
    A world that cannot answer degrades to {} (nobody's gear is read).
    """
    ids = raidgear.every_list_id()
    rows = rd.rows(
        raidgear.LIST_SQL.format(holes=", ".join(["%s"] * len(ids))),  # noqa: S608
        tuple(ids), what="item_template gear lists") if ids else []
    return {int(r["entry"]): r for r in rows}


# The resistance half alone, for a realm whose item_template predates the
# ItemLevel column: the readiness card then says the gear could not be read
# rather than the whole worn read dropping to nothing.
_RAID_WORN_OLD = (
    "SELECT c.name, ci.slot, it.fire_res FROM characters c "
    "JOIN character_inventory ci ON ci.guid = c.guid AND ci.bag = 0 "
    "AND ci.slot < %s JOIN item_instance ii ON ii.guid = ci.item "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE c.name IN ({holes})"
)
# WHERE A REAGENT COMES FROM, AS THIS REALM ANSWERS IT, and the three tables
# are three different answers rather than one with a flag. A herb is a node, a
# vial is a vendor, an elemental's mote is a drop, and a reagent in none of the
# three is one NOTHING THIS PAGE READS accounts for - which is not the same as
# one that cannot be got, and the page says so in those words.
#
# DISTINCT is load bearing on all three: a vial sold by ninety vendors is
# ninety rows and one answer.
# `Reference = 0` ON BOTH LOOT READS, and it is a correctness filter rather
# than a narrowing. A loot row with a Reference does NOT hold an item entry in
# its `Item` column, it holds a reference id into reference_loot_template, so
# matching `Item IN (...)` against one reads a reference number as an item
# number and reports that a herb drops off a creature because some unrelated
# reference happens to share its entry. The loot board and the dungeon plan
# both carry this filter for the same reason. What lives BEHIND those
# references is not followed here either, so a reagent that only drops through
# one is reported as unaccounted rather than as dropped.
_RAID_VENDOR = ("SELECT DISTINCT item FROM acore_world.npc_vendor "
                "WHERE item IN ({holes})")
_RAID_CREATURE = ("SELECT DISTINCT Item AS item FROM "
                  "acore_world.creature_loot_template "
                  "WHERE Reference = 0 AND Item IN ({holes})")
_RAID_OBJECT = ("SELECT DISTINCT Item AS item FROM "
                "acore_world.gameobject_loot_template "
                "WHERE Reference = 0 AND Item IN ({holes})")

# WHO THE MAINTENANCE MEMBERS POST THEIR DUES TO, AND WHAT THEY HAVE POSTED
# (#234). The guild master of each guild the roster is in, and every dues
# letter in the command log. `kind = 'mail'` first so the read rides the
# (kind, status, updated_at) index rather than scanning the whole queue; the
# `source` prefix is guildwork's own, which no other pass writes.
# THE GUILD CRAFTING CORPS: each guild member's trades, so the page names the
# same posts the bridge's corps pass fills, and every craft the corps wrote.
# `kind = 'cast'` first, for the (kind, status, updated_at) index.
# THE GUILD JOBS (#194): what each member posted and sold for its guild, who
# knows Ritual of Summoning, and who has restarted naturally. `kind = 'mail'`
# and `kind = 'sell'` first, for the (kind, status, updated_at) index.
# EVERY MEMBER'S RECIPE TRADES (#248), for the designated-crafters register
# the Lineup page shows. The skill ids are crafters.TRADES, bound as values.
# The guild coordinator's runs, newest first: enough ended ones for the
# records guildrun.rates folds (ROLLING per key) and the Guild tab's list.
GUILD_RUNS_LIMIT = 500


# The bosses, by creature entry (guildrun.BOSSES_SQL): what tells a boss's kill
# from a trash pull in a family run's timeline.
def _run_bosses(rd) -> frozenset:
    rows = rd.rows(guildrun.BOSSES_SQL, (), what="instance_encounters")
    return frozenset(int(r["creditEntry"]) for r in rows if r.get("creditEntry"))


# THE GUILD CHAT FEED (#570). The asks a guild's members made in guild chat,
# newest first, and the answers to them. The guild name is a bound parameter
# and is only ever one of the configured guilds (guildrun.limits); `limit` is
# an int the handler clamped. The run an ask became is read by its ids
# (guildrun.by_ids), and carries these of its columns.
_GUILD_ASKS_SQL = (
    "SELECT id, guild, asker, kind, target, target_label, roles_needed, reason, "
    "said, created_at, expires_at, state, run_id "
    "FROM overseer_guild_ask WHERE guild = %s ORDER BY id DESC LIMIT %s"
)
_GUILD_ANSWERS_SQL = (
    "SELECT id, ask_id, member, role, stance, said, created_at, state "
    "FROM overseer_guild_answer WHERE ask_id IN ({holes}) ORDER BY id"
)
_GUILD_ASK_RUN_KEYS = (
    "id", "state", "outcome", "bosses_done", "bosses_total", "deaths", "ended_at",
    "keyword", "members", "why", "seconds_inside", "created_at",
)
# The asker's call for a pug in the faction's public channel (guildpug, #591);
# a world without the table reads none.
_GUILD_PUG_CALLS_SQL = (
    "SELECT ask_id, asker, seats, channel, said, created_at "
    "FROM overseer_guild_pug_call WHERE ask_id IN ({holes})"
)
GUILDCHAT_DEFAULT_LIMIT = 30
GUILDCHAT_MAX_LIMIT = 100


def _guildchat_limit(raw: str) -> int:
    try:
        n = int(raw)
    except (TypeError, ValueError):
        return GUILDCHAT_DEFAULT_LIMIT
    return max(1, min(GUILDCHAT_MAX_LIMIT, n))


def _fetch_guild_chat(guild: str, limit: int) -> dict:
    """The guild's recent asks, each with its answers and, once run, its run.

    A world without the ask tables answers an empty feed with `ready: false`
    rather than 503: the asks are read with the reader's must(), whose
    realmread.Gap the handler catches for a missing table (1146) only. A
    missing column is a real fault and still reaches the 503.
    """
    with realmread.Session(_connect) as rd:
        # must(), not rows(): a missing table (1146) must reach the
        # handler, which turns it into the `ready: false` answer.
        asks = rd.must(_GUILD_ASKS_SQL, (guild, limit))
        if not asks:
            return {"guild": guild, "ready": True, "asks": []}
        ids = [a["id"] for a in asks]
        answers = rd.rows(
            _GUILD_ANSWERS_SQL.format(holes=", ".join(["%s"] * len(ids))),
            tuple(ids), what="overseer_guild_answer")
        calls = rd.rows(
            _GUILD_PUG_CALLS_SQL.format(holes=", ".join(["%s"] * len(ids))),
            tuple(ids), what="overseer_guild_pug_call")
        run_ids = sorted({a["run_id"] for a in asks if a.get("run_id")})
        runs = [dict({k: r.get(k) for k in _GUILD_ASK_RUN_KEYS},
                     run_state=guildrun.run_state(r))
                for r in guildrun.by_ids(rd, run_ids)]
        # The same story the Guild tab tells about this run.
        guildrun.with_stories(rd, runs)
    by_ask: dict = {}
    for ans in answers:
        by_ask.setdefault(ans["ask_id"], []).append(dict(ans))
    by_run = {r["id"]: dict(r) for r in runs}
    by_call = {c["ask_id"]: dict(c) for c in calls}
    out = []
    for a in asks:
        row = dict(a)
        row["answers"] = by_ask.get(a["id"], [])
        row["pug_call"] = by_call.get(a["id"])
        row["run"] = by_run.get(a.get("run_id")) if a.get("run_id") else None
        out.append(row)
    return {"guild": guild, "ready": True, "asks": out}


# THE RAID SUPPLY'S READS (#275), per guild: what the guild holds of every
# item the Molten Core night wants, in bags, bank and guild bank; who knows each
# craft; and the guild bank's gold, which the auction budget is a share of.
# Bound by guild id and by raidsupply's own entry and spell lists.
_RAID_SUPPLY_HAVE = (
    "SELECT gm.guildid, ii.itemEntry AS entry, SUM(ii.count) AS count "
    "FROM guild_member gm JOIN character_inventory ci ON ci.guid = gm.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "WHERE gm.guildid IN ({guilds}) AND ii.itemEntry IN ({entries}) "
    "GROUP BY gm.guildid, ii.itemEntry"
)
_RAID_SUPPLY_GBANK = (
    "SELECT gb.guildid, ii.itemEntry AS entry, SUM(ii.count) AS count "
    "FROM guild_bank_item gb JOIN item_instance ii ON ii.guid = gb.item_guid "
    "WHERE gb.guildid IN ({guilds}) AND ii.itemEntry IN ({entries}) "
    "GROUP BY gb.guildid, ii.itemEntry"
)
_RAID_SUPPLY_KNOWN = (
    "SELECT gm.guildid, c.name, s.spell FROM guild_member gm "
    "JOIN characters c ON c.guid = gm.guid "
    "JOIN character_spell s ON s.guid = gm.guid "
    "WHERE gm.guildid IN ({guilds}) AND s.spell IN ({spells})"
)
_RAID_SUPPLY_MONEY = (
    "SELECT guildid, BankMoney AS bank FROM guild WHERE guildid IN ({guilds})"
)
_RAID_SUPPLY_SPELL_DBC = (
    "SELECT ID AS spell_id, Reagent_1, Reagent_2, Reagent_3, Reagent_4, "
    "Reagent_5, Reagent_6, Reagent_7, Reagent_8, "
    "ReagentCount_1, ReagentCount_2, ReagentCount_3, ReagentCount_4, "
    "ReagentCount_5, ReagentCount_6, ReagentCount_7, ReagentCount_8 "
    "FROM acore_world.spell_dbc "
    "WHERE ID IN ({spells})"
)
_RAID_SUPPLY_SEAT_REAGENTS = (
    "SELECT gm.guildid, c.name, ii.itemEntry AS entry, SUM(ii.count) AS count "
    "FROM guild_member gm "
    "JOIN characters c ON c.guid = gm.guid "
    "JOIN character_inventory ci ON ci.guid = gm.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "WHERE gm.guildid IN ({guilds}) AND ii.itemEntry IN ({entries}) "
    "AND ((ci.bag = 0 AND ci.slot BETWEEN 23 AND 38) "
    "OR ci.bag IN (SELECT bag.item FROM character_inventory bag "
    "WHERE bag.guid = ci.guid AND bag.bag = 0 AND bag.slot BETWEEN 19 AND 22)) "
    "GROUP BY gm.guildid, c.name, ii.itemEntry"
)
_RAID_SUPPLY_SEAT_DRINK = (
    "SELECT gm.guildid, c.name, SUM(ii.count) AS units "
    "FROM guild_member gm "
    "JOIN characters c ON c.guid = gm.guid "
    "JOIN character_inventory ci ON ci.guid = gm.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE gm.guildid IN ({guilds}) "
    "AND it.class = 0 AND it.subclass = 5 AND it.spellcategory_1 = %s "
    "AND ((ci.bag = 0 AND ci.slot BETWEEN 23 AND 38) "
    "OR ci.bag IN (SELECT bag.item FROM character_inventory bag "
    "WHERE bag.guid = ci.guid AND bag.bag = 0 AND bag.slot BETWEEN 19 AND 22)) "
    "GROUP BY gm.guildid, c.name"
)
_RAID_SUPPLY_GBANK_DRINK = (
    "SELECT gb.guildid, SUM(ii.count) AS units "
    "FROM guild_bank_item gb "
    "JOIN item_instance ii ON ii.guid = gb.item_guid "
    "JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE gb.guildid IN ({guilds}) "
    "AND it.class = 0 AND it.subclass = 5 AND it.spellcategory_1 = %s "
    "GROUP BY gb.guildid"
)
_RAID_SPELL_REAGENTS: dict | None = None


def _raid_spell_reagents(rd) -> dict:
    """Spell.dbc + spell_dbc reagent table for raid buffers, cached per process."""
    global _RAID_SPELL_REAGENTS
    if _RAID_SPELL_REAGENTS is None:
        buf_spells = sorted(raidsupply.ALL_BUFFER_SPELL_IDS)
        sql_rows = (
            rd.rows(
                _RAID_SUPPLY_SPELL_DBC.format(  # noqa: S608
                    spells=", ".join(["%s"] * len(buf_spells))),
                tuple(buf_spells), what="spell_dbc reagents")
            if buf_spells else []
        )
        _RAID_SPELL_REAGENTS = classreagents.load_spell_reagents(sql_rows=sql_rows)
    return _RAID_SPELL_REAGENTS


def _fetch_raid_supply(rd, guild_ids: list) -> dict:
    """guild id -> {have, knowers, bank, seat_reagents, seat_drink, ...}; guarded."""
    spell_reagents = _raid_spell_reagents(rd)
    reagent_entries = raidsupply.buffer_reagent_entries(spell_reagents)
    empty = lambda: {  # noqa: E731
        "have": {},
        "knowers": {},
        "bank": None,
        "seat_reagents": {},
        "seat_drink": {},
        "known_spells": {},
        "bank_reagents": {},
        "bank_drink": 0,
        "spell_reagents": spell_reagents,
    }
    out = {g: empty() for g in guild_ids}
    if not guild_ids:
        return out
    guilds = ", ".join(["%s"] * len(guild_ids))
    entries = sorted(raidsupply.SUPPLY_ENTRIES)
    gb_entries = sorted(raidsupply.SUPPLY_ENTRIES | reagent_entries)
    spells = sorted(set(raidsupply.SUPPLY_SPELLS) | set(raidsupply.ALL_BUFFER_SPELL_IDS))
    eholes = ", ".join(["%s"] * len(entries))
    gbholes = ", ".join(["%s"] * len(gb_entries))
    sholes = ", ".join(["%s"] * len(spells))
    rlist = sorted(reagent_entries)
    rholes = ", ".join(["%s"] * len(rlist))
    held = rd.rows(_RAID_SUPPLY_HAVE.format(guilds=guilds, entries=eholes),  # noqa: S608
                   (*guild_ids, *entries), what="character_inventory supply")
    banked = rd.rows(_RAID_SUPPLY_GBANK.format(guilds=guilds, entries=gbholes),  # noqa: S608
                     (*guild_ids, *gb_entries), what="guild_bank_item")
    known = rd.rows(_RAID_SUPPLY_KNOWN.format(guilds=guilds, spells=sholes),  # noqa: S608
                    (*guild_ids, *spells), what="character_spell supply")
    money = rd.rows(_RAID_SUPPLY_MONEY.format(guilds=guilds),  # noqa: S608
                    tuple(guild_ids), what="guild")
    seat_reagent_rows = (
        rd.rows(_RAID_SUPPLY_SEAT_REAGENTS.format(guilds=guilds, entries=rholes),  # noqa: S608
                (*guild_ids, *rlist), what="character_inventory buffer reagents")
        if rlist else []
    )
    seat_drink_rows = rd.rows(
        _RAID_SUPPLY_SEAT_DRINK.format(guilds=guilds),  # noqa: S608
        (*guild_ids, restsupply.DRINK_CATEGORY),
        what="character_inventory drink",
    )
    gbank_drink_rows = rd.rows(
        _RAID_SUPPLY_GBANK_DRINK.format(guilds=guilds),  # noqa: S608
        (*guild_ids, restsupply.DRINK_CATEGORY),
        what="guild_bank_item drink",
    )
    for row in list(held) + list(banked):
        spot = out.setdefault(row.get("guildid"), empty())
        entry = int(row.get("entry") or 0)
        count = int(row.get("count") or 0)
        if entry in raidsupply.SUPPLY_ENTRIES:
            spot["have"][entry] = spot["have"].get(entry, 0) + count
    for row in banked:
        spot = out.setdefault(row.get("guildid"), empty())
        entry = int(row.get("entry") or 0)
        if entry in reagent_entries:
            spot["bank_reagents"][entry] = (
                spot["bank_reagents"].get(entry, 0) + int(row.get("count") or 0)
            )
    for row in known:
        spot = out.setdefault(row.get("guildid"), empty())
        spell = int(row.get("spell") or 0)
        name = str(row.get("name") or "")
        if spell in raidsupply.SUPPLY_SPELLS:
            spot["knowers"].setdefault(spell, []).append(name)
        if spell in raidsupply.ALL_BUFFER_SPELL_IDS and name:
            spot["known_spells"].setdefault(name, set()).add(spell)
    for row in money:
        spot = out.setdefault(row.get("guildid"), empty())
        spot["bank"] = int(row.get("bank") or 0)
    for row in seat_reagent_rows:
        spot = out.setdefault(row.get("guildid"), empty())
        name = str(row.get("name") or "")
        entry = int(row.get("entry") or 0)
        if name and entry > 0:
            by_entry = spot["seat_reagents"].setdefault(name, {})
            by_entry[entry] = by_entry.get(entry, 0) + int(row.get("count") or 0)
    for row in seat_drink_rows:
        spot = out.setdefault(row.get("guildid"), empty())
        name = str(row.get("name") or "")
        if name:
            spot["seat_drink"][name] = (
                spot["seat_drink"].get(name, 0) + int(row.get("units") or 0)
            )
    for row in gbank_drink_rows:
        spot = out.setdefault(row.get("guildid"), empty())
        spot["bank_drink"] += int(row.get("units") or 0)
    return out
# preraid's catalog of every piece the level 60 dungeons drop or reward. The
# world's loot tables do not change under a running server, so it is read once
# per process and kept (preraidcatalog.CatalogFlight, wow-overseer#3900). It is
# built on a session of its own, single flight, in the background: the
# readiness answer waits for it at most PRERAID_CATALOG_WAIT_SECONDS and
# otherwise says the plan is still being read, so a slow or failing catalog
# never takes the rest of the page down with it.
PRERAID_CATALOG_WAIT_SECONDS = float(
    os.environ.get("PRERAID_CATALOG_WAIT_SECONDS", "3")
)


def _preraid_catalog(rd) -> dict:
    """preraid's catalog from `rd`; {} when this realm cannot answer. Each read
    is timed, so a cold build's cost shows in the log by stage."""
    started = time.monotonic()
    stages: dict = {}

    def read(name: str, sql: str, args: tuple, what: str) -> list:
        began = time.monotonic()
        out = rd.rows(sql, args, what=what)
        stages[name] = round(time.monotonic() - began, 2)
        return out

    drops = read("drops", preraid.DROPS_SQL, (), "level 60 loot")
    anchors = read("anchors", preraid.ANCHORS_SQL, (), "wing bosses")
    rewards = read("rewards", preraid.REWARDS_SQL, (), "dungeon rewards")
    entries = preraid.catalog_entries(drops, rewards)
    items = read(
        "items",
        # S608: the placeholders are sized by a list this process owns; every
        # value is bound.
        preraid.ITEMS_SQL.format(holes=preraid.holes(len(entries))),  # noqa: S608
        tuple(entries) or (0,), "level 60 items")
    found = preraid.catalog(drops, anchors, rewards, items)
    log.info("raid: level 60 catalog read in %.2fs %s, %d pieces",
             time.monotonic() - started, stages, len(found))
    return found


def _build_preraid_catalog() -> dict:
    """The catalog on its own session, so a timeout here cannot take the
    readiness read's cursor down with it."""
    with realmread.Session(_connect) as rd:
        return _preraid_catalog(rd)


_CATALOG_FLIGHT = preraidcatalog.CatalogFlight(
    lambda: _build_preraid_catalog(), wait=PRERAID_CATALOG_WAIT_SECONDS
)


def _fetch_preraid(rd, names: list) -> dict:
    """The pre-raid plan's reads for `names`, on the raid fetch's cursor. The
    catalog comes from its flight, waited for at most the flight's wait; its
    state rides along so the view can say why there is no plan."""
    items, state = _CATALOG_FLIGHT.get()
    holes = preraid.holes(len(names))
    args = tuple(names)
    # S608: `holes` is a run of placeholders sized by a list this process
    # owns; every value is bound.
    return {
        "items": items,
        "catalog": state,
        "member_rows": rd.rows(preraid.MEMBERS_SQL.format(holes=holes),  # noqa: S608
                               args, what="preraid members"),
        "worn_rows": rd.rows(preraid.WORN_SQL.format(holes=holes),  # noqa: S608
                             args, what="preraid worn"),
        "rewarded_rows": rd.rows(
            preraid.PROGRESS_REWARDED_SQL.format(holes=holes),  # noqa: S608
            args, what="preraid quests rewarded"),
        "log_rows": rd.rows(
            preraid.PROGRESS_LOG_SQL.format(holes=holes),  # noqa: S608
            args, what="preraid quests held"),
        "held_rows": rd.rows(
            preraid.PROGRESS_ITEMS_SQL.format(holes=holes),  # noqa: S608
            args, what="preraid items held"),
    }


# THE METRIC WATCHER'S SNAPSHOTS (#891), for the alchemists' pace on the Raid
# tab. tools/metric_watcher.py appends one JSON object per run to this file;
# the server only reads its tail. Unset or unreadable is no snapshots, and the
# card says the pace is not yet measured.
METRIC_SNAPSHOTS = os.environ.get("METRIC_WATCHER_OUTPUT", "")
# A week of half-hourly snapshots is a few hundred kilobytes; the read seeks to
# this many bytes before the end, so a log that has grown for a year costs no
# more to read than one that has not.
METRIC_TAIL_BYTES = 4 * 1024 * 1024


def _metric_snapshots(path: str = "", days: int = raidsupply.PACE_DAYS) -> list:
    """The snapshots of the last `days` before the newest, oldest first.

    Only the last METRIC_TAIL_BYTES of the file are read, so the window is the
    last `days` OR whatever that tail holds, whichever is shorter. A week of
    snapshots fits in the tail many times over (see METRIC_TAIL_BYTES), so in
    practice it is the full `days`; a short tail only shortens the pace window.
    """
    path = path or METRIC_SNAPSHOTS
    if not path:
        return []
    try:
        with open(path, "rb") as stream:
            stream.seek(0, os.SEEK_END)
            size = stream.tell()
            stream.seek(max(0, size - METRIC_TAIL_BYTES))
            tail = stream.read()
    except OSError:
        log.warning("metric snapshots unreadable at the configured path")
        return []
    lines = tail.split(b"\n")
    if size > METRIC_TAIL_BYTES:
        lines = lines[1:]  # the first line was cut by the seek
    out = []
    for line in lines:
        try:
            record = json.loads(line)
        except (UnicodeDecodeError, ValueError):
            continue
        if isinstance(record, dict) and record.get("snapshot_epoch") is not None:
            out.append(record)
    out.sort(key=lambda r: int(r["snapshot_epoch"]))
    if not out:
        return []
    since = int(out[-1]["snapshot_epoch"]) - days * 86400
    return [r for r in out if int(r["snapshot_epoch"]) >= since]


def _fetch_raidgoals() -> dict:
    """Everything the raid-readiness view counts, on one connection.

    TWO PHASES AND NOT TWO CONNECTIONS. The three source reads bind ITEM
    ENTRIES, and the entries are whatever the realm just returned for the
    plan's names, so they cannot be bound until the item read has answered.
    Both phases share one cursor.

    Names come from bonds via family.roster() and never from the request,
    exactly as /api/armory and /api/family refuse a name. The guild read then
    widens that to whoever else is in their guild, which is how a page written
    for five stops being a page written for five.

    The roster read this borrows is defined with the loot board's below, and
    this section sits ABOVE that one deliberately. The
    recap suite slices its own fetch window from that function to the
    current-goal banner and forbids an unguarded read anywhere inside it, so a
    section dropped in there would be asserted about by a suite that knows
    nothing of it - and SPELLING THAT FUNCTION'S NAME here would move the
    START of their window into this docstring, which is a subtler version of
    the same fault and is how this paragraph came to be worded around it. The
    dungeon plan's fetch carries the same warning for the same reason.

    EVERY FAMILY, NOT bonds' ONE. The families are what find the guilds, and
    each guild gets its own readiness card, so the roster bound here is every
    family's names; `families` rides along for the handler to split by.
    """
    families = FAMILIES.families()
    names = FAMILIES.names()
    holes = ", ".join(["%s"] * len(names))
    plan_names = raidgoals.plan_item_names()
    name_holes = ", ".join(["%s"] * len(plan_names))
    spells = raidgoals.craft_spells()
    spell_holes = ", ".join(["%s"] * len(spells))
    # THE CATALOG STARTS FIRST, before any base read, so a cold build runs
    # beside them and never after them on the request's critical path. Nothing
    # waits on it here: _fetch_preraid collects it, bounded.
    _CATALOG_FLIGHT.start()
    with realmread.Session(_connect) as rd:
        # S608 throughout: every `holes` is a run of placeholders sized by
        # a list this process owns, and every VALUE is still bound by the
        # driver.
        guild = rd.rows(_RAID_GUILD.format(holes=holes),  # noqa: S608
                        tuple(names), what="guild_member")
        # WHO THE REST OF THE READS ARE ABOUT. The guild widens the roster
        # and every read below binds the WIDER list, or a guild of forty
        # would be counted against five characters' bags.
        roster = sorted({row["name"] for row in guild if row.get("name")}
                        | set(names))
        rholes = ", ".join(["%s"] * len(roster))
        items = rd.rows(_RAID_ITEMS.format(holes=name_holes),  # noqa: S608
                        tuple(plan_names), what="item_template")
        recipes = rd.rows(
            _RAID_RECIPES.format(holes=spell_holes),  # noqa: S608
            tuple(spells), what="item_template recipes")
        trainer = rd.rows(
            _RAID_TRAINER.format(holes=spell_holes),  # noqa: S608
            tuple(spells), what="trainer_spell")
        chars = rd.rows(_RAID_CHARS.format(holes=rholes),  # noqa: S608
                        tuple(roster), what="characters")
        skills = rd.rows(RECAP_SKILLS.format(holes=rholes),  # noqa: S608
                         tuple(roster), what="character_skills")
        known = rd.rows(
            _RAID_SPELLS.format(holes=rholes, spells=spell_holes),  # noqa: S608
            (*roster, *spells), what="character_spell")
        holdings = rd.rows(
            _RAID_HOLDINGS.format(holes=rholes),  # noqa: S608
            tuple(roster), what="character_inventory")
        list_items = _list_items(rd)
        crossings = rd.rows(
            raidready.HEALER_CROSSINGS_SQL.format(holes=rholes),  # noqa: S608
            tuple(roster), what="overseer_level healer pace")
        worn = rd.rows(_RAID_WORN.format(holes=rholes),  # noqa: S608
                       (len(armory.EQUIPPED_SLOTS), *roster),
                       fallback=_RAID_WORN_OLD.format(holes=rholes),  # noqa: S608
                       what="character_inventory worn")
        quests = raidready.ATTUNEMENT_QUESTS
        attuned = rd.rows(
            _RAID_ATTUNED.format(  # noqa: S608
                holes=rholes, quests=", ".join(["%s"] * len(quests))),
            (*roster, *quests), what="character_queststatus_rewarded")
        quest_log = rd.rows(
            _RAID_ATTUNE_LOG.format(  # noqa: S608
                holes=rholes, quests=", ".join(["%s"] * len(quests))),
            (*roster, *quests), what="character_queststatus")
        access = rd.rows(_RAID_ACCESS,
                         (raidgoals.MOLTEN_CORE,), what="dungeon_access_template")
        supply = _fetch_raid_supply(rd, sorted(
            {row["guildid"] for row in guild if row.get("guildid") is not None}))
        # THE PRE-RAID PLAN (#280), for the families only: a guild bot
        # has no drive that could send it after an upgrade.
        prep = _fetch_preraid(rd, names)
        # NO ENTRIES MEANS NOTHING TO BIND, and `IN ()` is a syntax error
        # rather than an empty result. Every reagent then reports that
        # this realm carries no item under its name, which is what
        # happened.
        entries = sorted({int(row["entry"]) for row in items
                          if row.get("entry") is not None})
        vendor: list = []
        creature: list = []
        objects: list = []
        if entries:
            eholes = ", ".join(["%s"] * len(entries))
            vendor = rd.rows(
                _RAID_VENDOR.format(holes=eholes),  # noqa: S608
                tuple(entries), what="npc_vendor")
            creature = rd.rows(
                _RAID_CREATURE.format(holes=eholes),  # noqa: S608
                tuple(entries), what="creature_loot_template")
            objects = rd.rows(
                _RAID_OBJECT.format(holes=eholes),  # noqa: S608
                tuple(entries), what="gameobject_loot_template")
    return {"item_rows": items, "recipe_rows": recipes,
            "trainer_rows": trainer, "char_rows": chars,
            "skill_rows": skills, "spell_rows": known,
            "holding_rows": holdings, "worn_rows": worn,
            "list_items": list_items, "level_rows": crossings,
            "vendor_rows": vendor, "creature_rows": creature,
            "object_rows": objects, "guild_rows": guild,
            "attuned_rows": attuned, "quest_rows": quest_log,
            "families": families, "supply": supply, "preraid": prep,
            "min_level": (int(access[0]["min_level"])
                          if access and access[0].get("min_level") else None)}
# --- what the guild can make, and what it cannot (tracker-476358ca) ---------------
#
# TEN WHOLE-SET READS IN TWO PHASES, AND THAT IS THE WHOLE COST STORY. This
# view is a cross product - every covered character against every trade against
# every recipe in it - and the obvious shape for it is a loop that asks the
# world for one trade's recipes, then one recipe's vendors, then one recipe's
# drops. That is thousands of round trips on an endpoint with no auth in front
# of it. Every read below covers EVERY trade at once and is bucketed in Python,
# and nothing in guildcraft.py goes back to the database.
#
# THE TWO PHASES ARE THE ROSTER AND EVERYTHING ELSE. Which characters this page
# covers is the family plus whoever shares a guild with them, and that is not
# known until the guild read has answered - so the skills and spells reads bind
# `guildcraft.covered_names`, the module's own answer, rather than a list this
# file works out for itself and lets drift.
#
# Guarded for both 1146 and 1054 like every other read in this file. A world
# without `guild_member` gets an empty guild and a page covering the family,
# rather than a 503 on a tab that has nothing to do with the missing table
# (tracker-ad69e9f0). This section sits above the recap's reads for the same reason
# `fetch_dungeonplan` below does: it must stay OUTSIDE the recap suite's fetch
# window.

# The trade skill ids, inlined as text rather than bound, exactly as
# bridge.py's `_TRADE_SKILL_IDS` is and for the same reason: every element is
# an int from goals.SKILL_IDS, a table in this repository, and NOTHING a caller
# can reach ever touches it. /api/trades takes no parameters at all, except
# the opt-in `skill`, which is only ever compared with craftbook keys.
#
# THAT IS ALSO WHAT EVERY `noqa: S608` BELOW IS SAYING. ruff sees a query
# built by concatenation and cannot tell a constant from a request; the
# fragments joined into these six are this constant, `_TRADE_RECIPE_ITEMS`
# (itself built from this one) and `guildcraft.RECIPE_CLASS`, all of them ints
# and column names from code in this repository. Every VALUE that varies is
# still bound by the driver, and the markers are anchored on the FIRST line of
# each expression because that is where ruff anchors the rule - a marker on the
# line carrying the `+` silences nothing, which bridge.py learned first.
_TRADE_SKILL_LIST = ", ".join(str(i) for i in guildcraft.recipe_skills())

# EVERY GUILD THE COVERED CHARACTERS ARE IN, and their whole membership. Not a
# guild named in the request: there is no request parameter here, exactly as
# /api/armory and /api/family refuse a name. The family is in none of this
# realm's twenty guilds today, so this returns nothing and the page says so.
_TRADE_GUILD = (
    "SELECT g.name AS guild, c.name FROM guild_member gm "
    "JOIN guild g ON g.guildid = gm.guildid "
    "JOIN characters c ON c.guid = gm.guid "
    "WHERE gm.guildid IN (SELECT guildid FROM guild_member WHERE guid IN "
    "(SELECT guid FROM characters WHERE name IN ({holes})))"
)
# `map` IS READ FOR THE SPECIALIZATION VIEW AND NOT FOR THE RECIPE LIST. A
# specialization is taken by handing a quest in to ONE named NPC, and
# mod-overseer's ResolveTravelTarget refuses a spawn on another map outright
# (mod_overseer.cpp:10044) because there is no navmesh across an ocean. So
# which continent a character is standing on is the difference between "a long
# walk" and "a refusal", and professions.py's BLOCKERS records that leaving
# that unmeasured misled an investigation for long enough to matter.
# Backticked: `map` reads as a keyword to enough tooling to be worth it.
_TRADE_MEMBERS = (
    "SELECT name, level, class, `map` FROM characters WHERE name IN ({holes})"
)
# `max` IS THE HALF THAT MAKES THE VALUE MEAN ANYTHING. A tailoring of 1 out of
# 75 and a tailoring of 1 out of 300 are different characters, and the ceiling
# is also what bounds which missing recipes this page is willing to list.
# Backticked because it is a function name everywhere else in SQL.
_TRADE_SKILLS = (
    "SELECT c.name, cs.skill, cs.value, cs.`max` FROM characters c "  # noqa: S608 - joined fragments are constants, not caller input
    "JOIN character_skills cs ON cs.guid = c.guid "
    "WHERE c.name IN ({holes}) AND cs.skill IN (" + _TRADE_SKILL_LIST + ")"
)
# THE SPELLBOOK IS WHAT "KNOWS A RECIPE" MEANS. A crafting recipe IS a spell,
# so the only honest test for "do they already know this" is whether the craft
# spell a recipe item teaches is in their `character_spell` rows.
_TRADE_SPELLS = (
    "SELECT c.name, sp.spell FROM characters c "
    "JOIN character_spell sp ON sp.guid = c.guid WHERE c.name IN ({holes})"
)
# WHAT THE FAMILY DECIDED, which is allowed to disagree with what the world
# granted and is the more interesting half when it does. professions.py's whole
# design is that this column never causes a `character_skills` row.
_TRADE_ROSTER = "SELECT name, professions FROM overseer_roster"
# EVERY RECIPE ITEM IN THE WORLD, narrowed to the trades this page is about.
# class 9 is Recipe, which is every recipe, pattern, plan, formula, design,
# technique and manual. `spellid_2 > 0` is what makes it a recipe that TEACHES
# something rather than a token: the taught craft spell is the only bridge back
# to `character_spell` this database has, because skilllineability_dbc is empty
# on this realm.
_TRADE_RECIPES = (
    "SELECT it.entry, it.RequiredSkill, it.RequiredSkillRank, "  # noqa: S608 - joined fragments are constants, not caller input
    + _ITEM_TEMPLATE_COLUMNS + " FROM acore_world.item_template it "
    "WHERE it.class = " + str(guildcraft.RECIPE_CLASS) + " "
    "AND it.RequiredSkill IN (" + _TRADE_SKILL_LIST + ") AND it.spellid_2 > 0"
)
# The one table on this realm that DOES map a spell to a skill line. It carries
# no name, which is why the page counts trainer crafts and never names them.
# DISTINCT because one spell is taught by many trainers and would otherwise be
# counted once per trainer.
_TRADE_TRAINER = (
    "SELECT DISTINCT SpellId, ReqSkillLine, ReqSkillRank, ReqLevel "
    "FROM acore_world.trainer_spell "
    "WHERE ReqSkillLine IN (" + _TRADE_SKILL_LIST + ")"
)
# WHAT SKILL A CRAFT ASKS FOR, AND WHICH SPECIALIZATION GATES IT. Two tables,
# unioned, because a craft reaches a character by two different roads and each
# road records the same two facts in its own columns: `trainer_spell` for one
# bought from a trainer and class-9 `item_template` for one that exists as a
# pattern or a plan.
#
# READING ONLY THE TRAINER TABLE WAS A MEASURED MISTAKE and this comment is the
# receipt. The three tailoring specializations gate NO trainer row on this
# realm - their crafts are recipe items carrying `RequiredSpell` - so a gate map
# built from `trainer_spell` alone reported Spellfire, Mooncloth and Shadoweave
# as unlocking zero crafts each, and Weaponsmith as unlocking 6 instead of 9, on
# the one view whose whole job is to count.
#
# `ReqSkillRank` FROM THIS READ IS THE ONLY TRUSTWORTHY RANK. The DBC field that
# looks like it should be the learn gate, SkillLineAbility.ReqSkillValue, is 1
# for 439 of 439 tailoring abilities and 508 of 525 blacksmithing ones; see
# tradespec.effective_rank. UNION rather than UNION ALL: one craft sold by
# nine trainers at the same rank is one row, not nine.
_TRADE_CRAFT_FACTS = (
    "SELECT DISTINCT SpellId, ReqSkillRank, ReqAbility1 "  # noqa: S608 - joined fragments are constants, not caller input
    "FROM acore_world.trainer_spell "
    "WHERE ReqSkillLine IN (" + _TRADE_SKILL_LIST + ") "
    "UNION "
    "SELECT spellid_2, RequiredSkillRank, RequiredSpell "
    "FROM acore_world.item_template "
    "WHERE class = " + str(guildcraft.RECIPE_CLASS) + " AND spellid_2 > 0 "
    "AND RequiredSkill IN (" + _TRADE_SKILL_LIST + ")"
)
# WHERE A RECIPE COMES FROM, THREE WAYS. The item filter is a SUBQUERY and not
# a bound list of entries: binding it would mean reading the recipes first and
# then sending a few thousand ids back over the wire, which is the same rows
# twice. ONE SPAWN per creature, the lowest guid, as a scalar subquery: joined
# plainly, a vendor with twelve spawn rows would be twelve copies of the same
# sentence, and the basis says only one is named.
_TRADE_RECIPE_ITEMS = (
    "SELECT entry FROM acore_world.item_template "  # noqa: S608 - joined fragments are constants, not caller input
    "WHERE class = " + str(guildcraft.RECIPE_CLASS) + " "
    "AND RequiredSkill IN (" + _TRADE_SKILL_LIST + ")"
)
_TRADE_VENDORS = (
    "SELECT nv.item, ct.name, cr.map, cr.position_x, cr.position_y "  # noqa: S608 - joined fragments are constants, not caller input
    "FROM acore_world.npc_vendor nv "
    "JOIN acore_world.creature_template ct ON ct.entry = nv.entry "
    "LEFT JOIN acore_world.creature cr ON cr.guid = "
    "(SELECT MIN(guid) FROM acore_world.creature WHERE id = ct.entry) "
    "WHERE nv.item IN (" + _TRADE_RECIPE_ITEMS + ")"
)
# `Reference = 0` is the same filter the loot board and the dungeon plan both
# carry: a row with a Reference points at reference_loot_template rather than
# at an item. What lives behind those references is NOT followed, which is
# where most world drops live, and the page's own basis says so rather than
# letting a recipe with no row read as a recipe with nowhere to come from.
_TRADE_DROPS = (
    "SELECT clt.Item AS item, clt.Chance, ct.name, ct.minlevel, ct.maxlevel, "  # noqa: S608 - joined fragments are constants, not caller input
    "cr.map, cr.position_x, cr.position_y "
    "FROM acore_world.creature_loot_template clt "
    "JOIN acore_world.creature_template ct ON ct.lootid = clt.Entry "
    "LEFT JOIN acore_world.creature cr ON cr.guid = "
    "(SELECT MIN(guid) FROM acore_world.creature WHERE id = ct.entry) "
    "WHERE clt.Reference = 0 AND clt.Item IN (" + _TRADE_RECIPE_ITEMS + ")"
)
# TEN REWARD COLUMNS AND NO WAY TO UNPIVOT THEM. quest_template carries four
# fixed rewards and six choices as ten separate columns, so a UNION of ten
# narrow reads is what turns them into rows. Written as a UNION rather than as
# a join on `IN (ten columns)` because each arm's subquery is materialised once
# and probed by index, while the join shape makes the optimiser's choice the
# difference between a hash probe and a scan of the whole quest table per item.
_TRADE_QUEST_COLUMNS = (
    "RewardItem1", "RewardItem2", "RewardItem3", "RewardItem4",
    "RewardChoiceItemID1", "RewardChoiceItemID2", "RewardChoiceItemID3",
    "RewardChoiceItemID4", "RewardChoiceItemID5", "RewardChoiceItemID6",
)
_TRADE_QUESTS = " UNION ".join(
    "SELECT %s AS item, ID, LogTitle, QuestLevel "  # noqa: S608 - joined fragments are constants, not caller input
    "FROM acore_world.quest_template "
    "WHERE %s IN (%s)" % (column, column, _TRADE_RECIPE_ITEMS)
    for column in _TRADE_QUEST_COLUMNS
)


def _fetch_guildcraft(groups: list[tuple[str, list[str]]] | None = None) -> dict:
    """Every trade, every recipe in it, and where each one can be got.

    One connection. The world reads (recipes, trainers, vendors, drops,
    quests) happen ONCE whatever the number of families; the four reads that
    bind a roster happen once per family, because each family's guild is its
    own answer. Names come from the roster table (every family) or from
    bonds via family.roster(), never from the request, exactly as
    /api/armory and /api/family refuse a name parameter.

    THE SECOND PHASE IS THE POINT. `covered` is the family plus their guild,
    and it is `guildcraft.covered_names` that decides it, so the two reads that
    bind a roster cannot fall behind the list the page draws rows for. A name
    with a row and no spells read would render as "knows nothing", which is a
    claim rather than a gap.

    Returns the world rows at the top level and one dict of roster rows per
    family under "families", keyed as `groups` is.
    """
    groups = groups if groups is not None else [("", family.roster())]
    with realmread.Session(_connect) as rd:
        per_family = {}
        for key, names in groups:
            holes = ", ".join(["%s"] * len(names))
            # S608 on every roster read below: `holes` is a run of "%s"
            # placeholders sized by the roster's length, and every VALUE
            # is still bound by the driver. The skill-id lists are ints
            # from goals.SKILL_IDS and no request can reach them.
            guild = rd.rows(_TRADE_GUILD.format(holes=holes),  # noqa: S608
                            tuple(names), what="guild_member")
            covered = guildcraft.covered_names(names, guild)
            choles = ", ".join(["%s"] * len(covered))
            members = rd.rows(_TRADE_MEMBERS.format(holes=choles),  # noqa: S608
                              tuple(covered), what="characters")
            skills = rd.rows(_TRADE_SKILLS.format(holes=choles),  # noqa: S608
                             tuple(covered), what="character_skills")
            spells = rd.rows(_TRADE_SPELLS.format(holes=choles),  # noqa: S608
                             tuple(covered), what="character_spell")
            per_family[key] = {"guild_rows": guild, "member_rows": members,
                               "skill_rows": skills, "spell_rows": spells}
        # THE ONE READ WHOSE ABSENCE CHANGES A SENTENCE. An empty list here
        # is either "nobody is assigned anything" or "the column is not in
        # this world yet", and those are different admissions, so the page
        # is told which it got rather than being left to guess from a
        # length.
        roster_rows = rd.rows(_TRADE_ROSTER, (), what="overseer_roster")
        recipes = rd.rows(_TRADE_RECIPES, (), what="item_template")
        trainer = rd.rows(_TRADE_TRAINER, (), what="trainer_spell")
        crafts = rd.rows(_TRADE_CRAFT_FACTS, (), what="trainer_spell")
        vendors = rd.rows(_TRADE_VENDORS, (), what="npc_vendor")
        drops = rd.rows(_TRADE_DROPS, (), what="creature_loot_template")
        quests = rd.rows(_TRADE_QUESTS, (), what="quest_template")
    return {"families": per_family, "roster_rows": roster_rows,
            "recipe_rows": recipes, "trainer_rows": trainer,
            "vendor_rows": vendors, "drop_rows": drops, "quest_rows": quests,
            # NOT A build_guildcraft ARGUMENT. It feeds tradespec, which is the
            # other half of this view, and the handler lifts it out before the
            # rest of this dict is splatted. Carried in the same fetch on
            # purpose: it is one more read on a connection that is already
            # open, against tables the same trip already visited, and a second
            # fetch would be a second connection for one query.
            "craft_rows": crafts,
            "roster_read": bool(roster_rows)}


# --- which dungeon is worth running next (tracker-592dc6a5) ------------------------
#
# THREE WHOLE-WORLD READS, AND THAT IS THE WHOLE COST STORY. This view is a
# cross product - every dungeon's boss loot against all five characters - and
# the obvious shape for it is a loop that asks the world for one dungeon's
# encounters and one dungeon's loot at a time. That is forty round trips for
# twenty dungeons on an endpoint with no auth in front of it. The catalogue,
# the encounters and the loot each arrive ONCE for every map at the same time,
# bucketed by map in Python, and nothing in dungeonplan.py goes back to the
# database.
#
# THE MAP LIST COMES FROM THE CATALOGUE AND NEVER FROM THE CALLER. There is no
# parameter on this endpoint at all: it asks about every dungeon, so there is
# nothing for a request to steer. The map ids bound into the two reads below
# are the ones the world's own access table just handed over.
#
# Guarded for both 1146 and 1054 like every other read in this file. A world
# without dungeon_access_template gets an empty catalogue and a page that says
# so, rather than a 503 on a tab that has nothing to do with the missing
# table (tracker-ad69e9f0).
PLAN_CATALOGUE = (
    "SELECT map_id, difficulty, min_level, max_level, comment "
    "FROM acore_world.dungeon_access_template ORDER BY map_id, difficulty"
)
# `difficulty` is what picks ONE row per map when a map has several. A world
# whose table predates that column still gets its dungeons, and _catalogue
# treats the missing value as difficulty 0, which is the row it would have
# picked anyway.
PLAN_CATALOGUE_OLD = (
    "SELECT map_id, min_level, max_level, comment "
    "FROM acore_world.dungeon_access_template ORDER BY map_id"
)
# THE MAP HAS TO COME OFF THE SPAWN, because instance_encounters carries no
# map column: the worldserver reads that from DungeonEncounter.dbc, which this
# service will never see. `creditType` 0 is a creature and 1 is a SPELL, and
# without that filter the join reads a spell id as a creature entry and names
# an encounter after whatever creature happens to share the number.
#
# DISTINCT IS LOAD BEARING. A boss with two spawn rows on the same map is two
# rows out of this join and would be counted as two bosses.
PLAN_ENCOUNTERS = (
    "SELECT DISTINCT cr.map AS map_id, ie.creditEntry AS creature, ct.name "
    "FROM acore_world.instance_encounters ie "
    "JOIN acore_world.creature_template ct ON ct.entry = ie.creditEntry "
    "JOIN acore_world.creature cr ON cr.id = ie.creditEntry "
    "WHERE ie.creditType = 0 AND cr.map IN ({holes})"
)
# The loot board's own query widened from one map to all of them. The spawn
# test stays a SUBQUERY rather than becoming a fourth join for the reason
# above: joined, a boss with two spawns would multiply every one of its loot
# rows by two. `Reference = 0` is the same filter the loot board and the
# achievements drop query both carry - a row with a Reference points at
# reference_loot_template rather than at an item, so joining it on
# `it.entry = clt.Item` surfaces something unrelated as a boss drop. What
# lives behind those references is not followed, and the basis says so.
# NO `Chance` AND NO `GroupId`, WHICH THE LOOT BOARD'S OWN VERSION SELECTS.
# Those two are what `recap._chance` turns into "80%" or "one roll shared with
# three others", and this page does not ask how likely anything is - the loot
# board asks that one dungeon at a time, and the basis says so. Selecting them
# here would be two unread columns on the widest read this service makes, and
# the next person to see them would reasonably add the sentence they support.
PLAN_LOOT = (
    "SELECT clt.Item, ct.entry AS creature, " + _ITEM_TEMPLATE_COLUMNS + " "
    "FROM acore_world.creature_loot_template clt "
    "JOIN acore_world.creature_template ct ON ct.lootid = clt.Entry "
    "JOIN acore_world.item_template it ON it.entry = clt.Item "
    "WHERE clt.Reference = 0 AND ct.entry IN "
    "(SELECT DISTINCT id FROM acore_world.creature WHERE map IN ({holes})) "
    "AND ct.entry IN "
    "(SELECT creditEntry FROM acore_world.instance_encounters "
    "WHERE creditType = 0)"
)
# WHERE THE FAMILY ARE STANDING, which is the half of "is it on their
# continent" that is about them rather than about the dungeon. `map` is on
# the characters row already, so this is _RECAP_CHARS with one more column
# rather than a second read.
PLAN_CHARS = (
    "SELECT name, level, class, map, race FROM characters WHERE name IN ({holes})"
)
PLAN_CHARS_OLD = (
    "SELECT name, level, class, map FROM characters WHERE name IN ({holes})"
)
# BOTH FAMILIES, BY THE ROSTER'S OWN `family` COLUMN (#81). bonds knows one
# family; the roster knows who is in the world. The path is drawn once per
# family, so the Horde family is not a second page somebody has to find.
_PLAN_FAMILIES = (
    "SELECT name, family FROM overseer_roster "
    "WHERE family IS NOT NULL AND family <> '' ORDER BY `lead` DESC, name"
)
# WHICH RUNS EACH FAMILY HAS ALREADY MADE, so a step can say "started 12, cleared
# 1" rather than leaving the operator to remember. Only three columns, because
# the path needs nothing else; the thinner fallback is for a realm whose table
# predates `outcome`, and it reads as "never cleared" rather than a 503.
_PLAN_RUNS = ("SELECT leader_name, map_id, outcome FROM overseer_dungeon_run "
              "WHERE leader_name IN ({holes})")
_PLAN_RUNS_OLD = ("SELECT leader_name, map_id FROM overseer_dungeon_run "
                  "WHERE leader_name IN ({holes})")


def fetch_dungeonplan() -> dict:
    """Every dungeon, every boss drop, and what both families and their guilds
    are wearing.

    One connection, and none of the reads is per dungeon. Names come from the
    roster and the guild tables and never from the request, exactly as
    /api/armory and /api/family refuse a name parameter.

    The two roster reads this borrows are defined with the loot board's
    below, and this section sits ABOVE that one deliberately. The
    recap suite slices its own fetch window from that function to the
    current-goal banner and forbids an unguarded read anywhere inside it, so a
    section dropped in there would be asserted about by a suite that knows
    nothing of it.
    """
    with realmread.Session(_connect) as rd:
        catalogue = rd.rows(PLAN_CATALOGUE, (),
                            fallback=PLAN_CATALOGUE_OLD,
                            what="dungeon_access_template")
        # THE UNION, AND THE MODULE DECIDES IT. dungeonplan.map_ids is the
        # one answer to which maps get a row, and it is asked here so the
        # reads cannot fall behind it. NO MAPS MEANS NOTHING TO BIND, and
        # `IN ()` is a syntax error rather than an empty result.
        maps = dungeonplan.map_ids(catalogue, achievements.MAP_NAMES)
        encounters: list = []
        loot: list = []
        if maps:
            mholes = ", ".join(["%s"] * len(maps))
            encounters = rd.rows(
                PLAN_ENCOUNTERS.format(holes=mholes),  # noqa: S608
                tuple(maps), what="instance_encounters")
            loot = rd.rows(
                PLAN_LOOT.format(holes=mholes),  # noqa: S608
                tuple(maps), what="creature_loot_template")
        queue_views = _queue_views(rd)
        families: dict = {}
        for row in rd.rows(_PLAN_FAMILIES, (), what="overseer_roster"):
            if row.get("family") and row.get("name"):
                families.setdefault(row["family"], []).append(row["name"])
        if not families:
            # No roster rows: the one family bonds knows, exactly as the
            # Family tab degrades, and no family at all when bonds has
            # none either.
            roster = family.roster()
            families = {roster[0]: roster} if roster else {}
        names = [n for members in families.values() for n in members]
        # NOBODY TO BIND MEANS NOTHING TO READ: `IN ()` is a syntax error,
        # not an empty result, so the character reads are skipped and the
        # page says the roster names no family.
        guild_rows: list = []
        chars: list = []
        worn: list = []
        skills: list = []
        runs: list = []
        quest_rows: list = []
        rewarded: list = []
        records: dict = {}
        if names:
            holes = ", ".join(["%s"] * len(names))
            # S608 on the roster reads: `holes` is a run of placeholders
            # sized by the roster, and every VALUE is bound by the driver.
            guild_rows = rd.rows(
                LINEUP_GUILD.format(holes=holes),  # noqa: S608
                tuple(names), what="guild_member")
            # THE GUILD'S MEMBERS TOO, because the page counts who in the
            # guild would gain. Measured on the dev realm with a guild of
            # 71 and a second of 5: the whole fetch takes about 0.2s.
            everyone = sorted(set(names) | {r["name"] for r in guild_rows})
            eholes = ", ".join(["%s"] * len(everyone))
            chars = rd.rows(
                PLAN_CHARS.format(holes=eholes),  # noqa: S608
                tuple(everyone), fallback=PLAN_CHARS_OLD.format(holes=eholes),  # noqa: S608
                what="characters")
            worn = rd.rows(
                RECAP_WORN.format(holes=eholes),  # noqa: S608
                (len(armory.EQUIPPED_SLOTS), *everyone), what="character_inventory")
            # Guarded like everything else, and the empty list this hands
            # back on a degraded schema is a real answer: an unknown
            # proficiency, which the basis says out loud.
            skills = rd.rows(
                RECAP_SKILLS.format(holes=eholes),  # noqa: S608
                tuple(everyone), what="character_skills")
            # Bound to the roster: only runs the families led are drawn.
            runs = rd.rows(
                _PLAN_RUNS.format(holes=holes),  # noqa: S608
                tuple(names), fallback=_PLAN_RUNS_OLD.format(holes=holes),  # noqa: S608
                what="overseer_dungeon_run")
            # WHAT THE PLANNER READS (campaignplan.py), so the page's "next
            # planned" is the bridge's own heuristic over the same facts.
            quest_rows = rd.rows(campaignplan.QUESTS_SQL, (),
                                 what="quest_template")
            rewarded = rd.rows(
                campaignplan.REWARDED_SQL.format(holes=holes),
                tuple(names), what="character_queststatus_rewarded")
            # THE LADDER AND JEV'S REASONS (dungeonladder.py): per family,
            # the record the planner weighs, the door keys, what a capped
            # family's runs are worth, and the last dungeon choice Jev was
            # asked for. The bridge planner's own statements.
            records = _fetch_ladder_records(rd, families, chars)
    return {"catalogue_rows": catalogue, "encounter_rows": encounters,
            "loot_rows": loot, "char_rows": chars, "equipped_rows": worn,
            "skill_rows": skills, "families": families,
            "guild_rows": guild_rows, "run_rows": runs,
            "queue_views": queue_views, "quest_rows": quest_rows,
            "rewarded_rows": rewarded, "records": records}


# The level range of each dungeon's bosses, read once per process like the
# bridge planner's copy: the world does not change under a running server.
_LADDER_BOSSES: dict | None = None


def _ladder_bosses(rd) -> dict | None:
    """campaignplan.bosses off the world, read once; None when unread."""
    global _LADDER_BOSSES
    if _LADDER_BOSSES is None:
        found = campaignplan.bosses(rd.rows(
            campaignplan.BOSSES_SQL, (), what="instance_encounters"))
        if found:
            _LADDER_BOSSES = found
        return found or None
    return _LADDER_BOSSES


def _fetch_ladder_records(rd, families: dict, chars: list) -> dict:
    """family -> _fetch_ladder_record, and "" -> the world's boss levels."""
    levels = {r["name"]: int(r.get("level") or 0) for r in chars}
    records = {
        head: _fetch_ladder_record(
            rd, head, members,
            all(levels.get(n, 0) >= campaignplan.LEVEL_CAP for n in members))
        for head, members in families.items()
    }
    records[""] = {"bosses": _ladder_bosses(rd)}
    return records


def _fetch_ladder_record(rd, head: str, members: list, capped: bool) -> dict:
    """One family's rows for the ladder and Jev's reasons. Reads only.

    `capped` reads the pre-raid plan too, because at the level cap the
    doors are ranked by what their loot is worth to the family.
    """
    holes = campaignplan.holes(len(members))
    args = tuple(members)
    # S608: `holes` is a run of placeholders sized by the roster; every value
    # is bound by the driver.
    record = {
        "died": rd.rows(
            campaignplan.DEATHS_SQL.format(holes=holes),  # noqa: S608
            args + (campaignplan.DEATH_HOURS,), what="overseer_death"),
        "won": rd.rows(campaignplan.WON_SQL, (head,), what="overseer_loot_council"),
        "keys": rd.rows(
            campaignplan.KEYS_SQL.format(holes=holes),  # noqa: S608
            args, what="character_inventory"),
        "choice": rd.rows(
            campaignplan.CHOICE_SQL,
            (campaignplan.CHOICE_KIND, head[:12]), what="overseer_jev_judgment"),
        "upgrades": None,
        "progress": None,
    }
    if capped:
        prep = _fetch_preraid(rd, members)
        if prep["items"] and prep["member_rows"]:
            plans = [preraid.plan(m, prep["items"])
                     for m in preraid.members(prep["member_rows"],
                                              prep["worn_rows"])]
            record["upgrades"] = preraid.run_gains(plans)
            record["progress"] = preraid.progress(
                members, prep["rewarded_rows"], prep["log_rows"],
                prep["held_rows"])
    return record


# --- the campaign queue (#209) ------------------------------------------------
#
# Read beside the Dungeons page, the family banner and the Decree, which all
# draw it. The table is the bridge's; a realm whose bridge has not started
# since #209 has none, and every family then reads "nothing is queued".
_QUEUE_LEADERS = (
    "SELECT name, enabled, `lead`, family, dungeon_runs_done FROM overseer_roster"
)
_QUEUE_LEADERS_OLD = (
    "SELECT name, enabled, `lead`, dungeon_runs_done FROM overseer_roster"
)


def _queue_views(rd) -> dict:
    """family -> campaignqueue.view, off one cursor. {} on a bare schema."""
    queue_rows = rd.rows(campaignqueue.SELECT_PENDING_SQL, (), what=campaignqueue.TABLE)
    roster_rows = rd.rows(_QUEUE_LEADERS, (), fallback=_QUEUE_LEADERS_OLD,
                          what="overseer_roster")
    return campaignqueue.views(queue_rows, roster_rows)


def _fetch_queue_views() -> dict:
    with realmread.Session(_connect) as rd:
        return _queue_views(rd)


# --- the leveling route (levelroute.py) ---------------------------------------
#
# The bridge chooses; this reads the same facts and the choice it recorded, so
# the Family tab's "where we are, where next" is the bridge's own route. The
# world rows (hub quests and spawn cells) are read once per process, as the
# bridge reads them.
_LEVEL_WORLD: tuple | None = None
_LEVEL_POSITIONS = (
    "SELECT name, map_id, zone_id, pos_x, pos_y FROM overseer_snapshot "
    "WHERE name IN ({holes})"
)
_LEVEL_CHOICE = (
    "SELECT heuristic, jev, acted, created_at FROM overseer_jev_judgment "
    "WHERE kind = %s AND subject = %s ORDER BY id DESC LIMIT 1"
)


def _level_world(rd) -> tuple:
    global _LEVEL_WORLD
    if _LEVEL_WORLD is None:
        quests = rd.rows(levelroute.QUESTS_SQL, (), what="quest_template")
        spawns = rd.rows(levelroute.DANGER_SQL, (), what="creature")
        if quests and spawns:
            _LEVEL_WORLD = (tuple(quests), levelroute.cells(spawns))
        return (tuple(quests) or None, levelroute.cells(spawns) or None)
    return _LEVEL_WORLD


def _level_reads(names: list, key: str) -> dict:
    """The rows /api/levelroute is drawn from, for one family. Reads only."""
    holes = ", ".join(["%s"] * len(names))
    args = tuple(names)
    with realmread.Session(_connect) as rd:
        quests, spawns = _level_world(rd)
        return {
            "quests": quests,
            "spawns": spawns,
            "members": rd.rows(
                levelroute.MEMBERS_SQL.format(holes=holes), args, what="characters"),
            "rewarded": rd.rows(
                campaignplan.REWARDED_SQL.format(holes=holes), args,
                what="character_queststatus_rewarded"),
            "held": rd.rows(
                levelroute.HELD_SQL.format(holes=holes), args, what="character_queststatus"),
            "died": rd.rows(
                levelroute.DEATHS_SQL.format(holes=holes),
                args + (levelroute.DEATH_HOURS,), what="overseer_death"),
            "where": rd.rows(
                _LEVEL_POSITIONS.format(holes=holes), args, what="overseer_snapshot"),
            "choice": rd.rows(
                _LEVEL_CHOICE, (levelroute.KIND, key[:12]), what="overseer_jev_judgment"),
            "queue": _queue_views(rd).get(key) or {},
        }


def _fetch_levelroute(names: list, key: str) -> dict:
    """levelroute.page_view for one family, with the choice the bridge
    recorded and the family's campaign queue line. Names are lead first."""
    if not names:
        return levelroute.page_view(levelroute.Facts(family=key, members=()))
    got = _level_reads(names, key)
    spots = {r["name"]: r for r in got["where"]}
    facts = levelroute.Facts(
        family=key, members=tuple(got["members"]),
        here=levelroute.here_of(spots.get(names[0])),
        zones={n: int(r.get("zone_id") or 0) for n, r in spots.items()},
        quests=got["quests"], rewarded=levelroute.by_name(got["rewarded"], "quest"),
        held=levelroute.by_name(got["held"], "quest"), spawns=got["spawns"],
        deaths=levelroute.deaths(got["died"]))
    chosen, chooser = levelroute.recorded_choice(
        got["choice"][0] if got["choice"] else None)
    view = levelroute.page_view(facts, chosen, chooser)
    view["queue"] = got["queue"].get("line") or ""
    return view


# --- the run timeline (tracker-9a5a98e0) -----------------------------------
#
# The worldserver writes each dungeon run's phase changes and decisions to
# overseer_dungeon_run_event, because its container log rotates within
# minutes. The age is computed by the database so its clock and this
# process's cannot disagree about when a row was written.
_RUN_TIMELINE_TABLE = (
    "SELECT COUNT(*) AS n FROM information_schema.TABLES "
    "WHERE table_schema = DATABASE() AND table_name = 'overseer_dungeon_run_event'"
)
_RUN_TIMELINE = (
    "SELECT id, family, leader_name, character_name, run_id, campaign_id, "
    "run_number, portal, phase, kind, detail, "
    "TIMESTAMPDIFF(SECOND, created_at, NOW()) AS age_seconds "
    "FROM overseer_dungeon_run_event "
    "WHERE created_at > NOW() - INTERVAL %s HOUR ORDER BY id DESC LIMIT %s"
)
# The family members' deaths over the same hours, aged by the database the same
# way, which runstory reads each run's story from.
_RUN_TIMELINE_DEATHS = (
    "SELECT character_name, level, map, zone, killer_name, killer_type, killer_entry, "
    "TIMESTAMPDIFF(SECOND, created_at, NOW()) AS age_seconds "
    "FROM overseer_death WHERE character_name IN ({holes}) "
    "AND created_at > NOW() - INTERVAL %s HOUR ORDER BY id DESC LIMIT %s"
)


def _fetch_run_timeline() -> dict:
    """The timeline rows and the families they belong to, in one connection.

    Takes nothing from the request. A realm whose worldserver predates the
    table reads as `present = False` and the page says so, rather than a 503.
    """
    with realmread.Session(_connect) as rd:
        families: dict = {}
        for row in rd.rows(_PLAN_FAMILIES, (), what="overseer_roster"):
            if row.get("family") and row.get("name"):
                families.setdefault(row["family"], []).append(row["name"])
        table = rd.rows(_RUN_TIMELINE_TABLE, (), what="overseer_dungeon_run_event")
        present = bool(table and table[0].get("n"))
        rows = (rd.rows(_RUN_TIMELINE,
                        (runtimeline.WINDOW_HOURS, runtimeline.ROW_LIMIT),
                        what="overseer_dungeon_run_event")
                if present else [])
        names = sorted({n for members in families.values() for n in members})
        deaths = []
        if rows and names:
            deaths = rd.rows(
                _RUN_TIMELINE_DEATHS.format(  # noqa: S608 - placeholders only
                    holes=", ".join(["%s"] * len(names))),
                (*names, runtimeline.WINDOW_HOURS, runtimeline.ROW_LIMIT),
                what="overseer_death")
        bosses = _run_bosses(rd) if deaths else frozenset()
        reports = _run_reports(rd, rows, len(families) * runtimeline.RUNS_PER_FAMILY)
        clips = (rd.rows(_RUN_CLIPS_SQL, (runtimeline.WINDOW_HOURS,), what="run clips")
                 if rows else [])
    return {"rows": rows, "families": families, "present": present,
            "deaths": deaths, "bosses": bosses, "reports": reports, "clips": clips}


# The ledger's clear, boss kill and loot rows over the timeline's hours, aged by
# the database the same way the run rows are, so a run and its clips are
# matched on one clock. Newest first, so the cap sheds the oldest rows.
_RUN_CLIPS_SQL = (
    "SELECT event_key, kind, `character`, state, file_name, stream_path, detail,"
    " TIMESTAMPDIFF(SECOND, event_at, NOW()) AS age_seconds FROM overseer_clip"
    " WHERE kind IN ('clear', 'boss_kill', 'loot')"
    " AND state IN ('ready', 'no_view', 'failed')"
    " AND event_at > NOW() - INTERVAL %s HOUR"
    " ORDER BY event_at DESC LIMIT 2000"
)

# The ledger rows of these loot events, for the story links. Only the two
# states a story says something about.
_LOOT_CLIPS_SQL = (
    "SELECT event_key, kind, state, file_name, detail FROM overseer_clip"
    " WHERE event_key IN ({holes}) AND state IN ('ready', 'no_view')"
)


def _run_reports(rd, rows: list, limit: int) -> dict:
    """Each recent run's post-run report (tracker-7f29c893), by run id: the
    newest `limit` run ids in the timeline rows, read in batch through
    runreport.read_many, the same builder the bridge posts to Discord. A realm
    without the summary view shows no report rather than one that says nothing
    dropped."""
    ids = sorted({int(r.get("run_id") or 0) for r in rows} - {0}, reverse=True)[:limit]
    if not ids:
        return {}
    try:
        return runreport.read_many(rd.must, ids)
    except realmread.Gap:
        log.info("run reports unavailable (no overseer_dungeon_run_summary yet)")
        return {}


# --- the live dungeon recap and the loot board (tracker-f9005601) ------------------
#
# EVERY READ BELOW IS GUARDED FOR BOTH 1146 AND 1054, and this endpoint is the
# one most exposed to the pair. It joins five overseer_* tables written by the
# in-world module across migrations that land weeks apart, plus four world
# tables, and the two realms this image serves run different worldserver
# builds. The failures are the ones this file has already been bitten by:
#
#   1146 missing TABLE   turned the whole Achievements tab into a 503 on the
#                        live realm (tracker-ad69e9f0): it had overseer_event and no
#                        overseer_death.
#   1054 missing COLUMN  is the nastier one, because MySQL fails a SELECT
#                        naming an absent column WHOLE. tracker-fe6d9b7e is the
#                        worked example.
#
# `overseer_dungeon_run.outcome` arrived on 2026-09-02 and is exactly that
# shape of risk, so the run read has a thinner fallback naming only columns
# that have always been there.
_RECAP_RUNS = (
    "SELECT id, leader_name, map_id, state, started_at, last_progress_at, "
    "ended_at, ended_reason, outcome FROM overseer_dungeon_run "
    "ORDER BY started_at DESC LIMIT 200"
)
_RECAP_RUNS_OLD = (
    "SELECT id, leader_name, map_id, state, started_at, last_progress_at, "
    "ended_at, ended_reason FROM overseer_dungeon_run "
    "ORDER BY started_at DESC LIMIT 200"
)
# The whole equip history, not a window of it. recap.first_equips needs the
# EARLIEST row for each (character, item) pair, and the earliest row for gear
# somebody has worn for a fortnight is a fortnight old: narrowing this to the
# run would reproduce exactly the bug the module exists to fix. It is 355 rows
# on the live realm for five characters.
_RECAP_EQUIPS = (
    "SELECT character_name, kind, subject_id, subject_name, detail, map, zone, "
    "occurrences, first_seen, last_seen FROM overseer_event "
    "WHERE kind = 'item_equip' AND character_name IN ({holes})"
)
# The deaths of the open run the recap draws, from its start
# (recap.deaths_since, #795); with no run open, none are read.
_RECAP_DEATHS = (
    "SELECT character_name, map, zone, killer_name, killer_type, created_at "
    "FROM overseer_death WHERE character_name IN ({holes}) AND created_at >= %s"
)
_RECAP_SNAPSHOT = (
    "SELECT name, level, map_id, health, max_health, in_combat, updated_at "
    "FROM overseer_snapshot WHERE name IN ({holes})"
)
# The lockout the family is bound to. Every join is on an integer or on
# characters.name, which is utf8mb4_bin and outranks any collation it meets,
# so the 1267 trap tracker-9441cf48 documents cannot bite here.
_RECAP_INSTANCE = (
    "SELECT DISTINCT i.id, i.map, i.completedEncounters FROM instance i "
    "JOIN character_instance ci ON ci.instance = i.id "
    "JOIN characters c ON c.guid = ci.guid WHERE c.name IN ({holes})"
)
# The bosses, from the core's own encounter table narrowed to the creatures
# actually spawned on the map. instance_encounters carries no map column (the
# worldserver reads that from DungeonEncounter.dbc, which this service will
# never see), and the spawn table is what supplies it.
# `creditType` 0 is a creature and 1 is a SPELL, and there are 34 of the
# latter on this realm. Without the filter the join reads a spell id as a
# creature entry and names the encounter after whatever creature happens to
# share that number.
_RECAP_ENCOUNTERS = (
    "SELECT ie.entry, ie.creditEntry, ct.name "
    "FROM acore_world.instance_encounters ie "
    "JOIN acore_world.creature_template ct ON ct.entry = ie.creditEntry "
    "WHERE ie.creditType = 0 AND ie.creditEntry IN "
    "(SELECT DISTINCT id FROM acore_world.creature WHERE map = %s)"
)
_RECAP_LOOT = (
    # The item half of this list is _ITEM_TEMPLATE_COLUMNS, which is every
    # column a tooltip draws (tracker-62d60d99). It was eight of them, enough for a
    # name, a level and the class gate; a drop on this board opens its own
    # lines now, and they come from here rather than from wowhead. The rows
    # the PAYLOAD carries are narrowed by build_lootboard to the drops that
    # can be equipped at all, which is a fraction of what this selects.
    "SELECT clt.Entry, clt.Item, clt.Chance, clt.GroupId, ct.entry AS creature, "
    f"{_ITEM_TEMPLATE_COLUMNS} "
    "FROM acore_world.creature_loot_template clt "
    "JOIN acore_world.creature_template ct ON ct.lootid = clt.Entry "
    "JOIN acore_world.item_template it ON it.entry = clt.Item "
    # `Reference = 0` is the same filter the achievements drop query carries,
    # and for the same reason: a row with a Reference points at
    # reference_loot_template rather than at an item, so joining it on
    # `it.entry = clt.Item` can surface something unrelated as a boss drop.
    # The loot behind those references is not followed, and build_lootboard's
    # `basis` says so rather than letting the board read as complete.
    "WHERE clt.Reference = 0 AND ct.entry IN "
    "(SELECT DISTINCT id FROM acore_world.creature WHERE map = %s) "
    "AND ct.entry IN "
    "(SELECT creditEntry FROM acore_world.instance_encounters "
    "WHERE creditType = 0)"
)
_RECAP_CHARS = "SELECT name, level, class FROM characters WHERE name IN ({holes})"
RECAP_WORN = (
    "SELECT c.name, ci.slot, ii.itemEntry AS entry, it.name AS item_name, "
    "it.Quality AS quality, it.ItemLevel AS item_level, it.class, it.subclass, "
    "it.InventoryType AS inventory_type, it.displayid FROM characters c "
    "JOIN character_inventory ci ON ci.guid = c.guid AND ci.bag = 0 "
    "AND ci.slot < %s JOIN item_instance ii ON ii.guid = ci.item "
    "LEFT JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE c.name IN ({holes})"
)
_RECAP_ITEMS = (
    # Same widening, same reason (tracker-62d60d99). Bounded by recap.wanted_items,
    # which is already "only the items somebody has actually worn".
    "SELECT it.entry, " + _ITEM_TEMPLATE_COLUMNS + " "
    "FROM acore_world.item_template it WHERE it.entry IN ({holes})"
)
# WHAT EACH CHARACTER MAY ACTUALLY HOLD (tracker-5ed0815c). The loot board
# offered a staff to a rogue, because `item_template.allowable_class` was the
# only class gate it had and that column restricts nobody on a staff. Whether a
# character may hold a weapon is not on the item at all; it is one of these
# rows. `value` comes with it because the core's own test is
# `GetSkillValue(skill) == 0`, not "is there a row".
RECAP_SKILLS = (
    "SELECT c.name, cs.skill, cs.value FROM characters c "
    "JOIN character_skills cs ON cs.guid = c.guid WHERE c.name IN ({holes})"
)


def _fetch_recap(map_id: int | None, names: list[str] | None = None) -> dict:
    """Everything the recap and the loot board read, in one connection.

    `map_id` is the ONLY thing a caller may steer, it is an int the handler
    has already parsed, and it is bound by the driver. Names come from bonds
    via family.roster() and never from the request, exactly as /api/armory and
    /api/family refuse a name parameter, so every roster clause is a fixed IN
    list with no user input in it.

    ONE FAMILY'S RUNS. `names` is one family from the roster; the runs are
    the ones a member of it led. Unfiltered, a Horde run in Ragefire Chasm
    was drawn with the Alliance five as its party, all "not on the dungeon
    map". The filter is in Python because the runs read is already the
    newest 200 and the leader is a column on it.
    """
    names = family.roster() if names is None else names
    holes = ", ".join(["%s"] * len(names))
    with realmread.Session(_connect) as rd:
        runs = rd.rows(_RECAP_RUNS, (), fallback=_RECAP_RUNS_OLD,
                       what="overseer_dungeon_run")
        led = set(names)
        runs = [r for r in runs if r.get("leader_name") in led]
        # S608 on the roster reads below: `holes` is a run of placeholders
        # sized by len(family.roster()), and every VALUE is still bound by
        # the driver.
        equips = rd.rows(_RECAP_EQUIPS.format(holes=holes),  # noqa: S608
                         tuple(names), what="overseer_event")
        since = recap.deaths_since(runs)
        deaths = [] if since is None else rd.rows(
            _RECAP_DEATHS.format(holes=holes),  # noqa: S608
            (*names, since), what="overseer_death")
        snaps = rd.rows(_RECAP_SNAPSHOT.format(holes=holes),  # noqa: S608
                        tuple(names), what="overseer_snapshot")
        instances = rd.rows(_RECAP_INSTANCE.format(holes=holes),  # noqa: S608
                            tuple(names), what="instance")
        chars = rd.rows(_RECAP_CHARS.format(holes=holes),  # noqa: S608
                        tuple(names), what="characters")
        worn = rd.rows(RECAP_WORN.format(holes=holes),  # noqa: S608
                       (len(armory.EQUIPPED_SLOTS), *names), what="character_inventory")
        # GUARDED LIKE EVERYTHING ELSE HERE, and the empty list this hands
        # back on a degraded schema is a real answer rather than a silent
        # one: recap.family_members turns "no rows for this character" into an
        # unknown, and an unknown proficiency ranks the board exactly the
        # way it was ranked before and keeps printing the caveat that says
        # so. A failed read must not be able to empty the board.
        skills = rd.rows(RECAP_SKILLS.format(holes=holes),  # noqa: S608
                         tuple(names), what="character_skills")
        # TWO MAPS, AND THEY ARE ONLY USUALLY THE SAME ONE. The board is
        # whichever dungeon is being browsed; the progress bar is the map
        # the family is actually in. Both decisions are the module's, and
        # conflating them counted a Wailing Caverns lockout mask against
        # the Deadmines' encounter list.
        board = recap.board_map(runs, map_id)
        here = recap.run_map(runs)
        board_encounters = rd.rows(_RECAP_ENCOUNTERS, (board,),
                                   what="instance_encounters")
        encounters = board_encounters if here in (None, board) else (
            rd.rows(_RECAP_ENCOUNTERS, (here,), what="instance_encounters"))
        loot = rd.rows(_RECAP_LOOT, (board,), what="creature_loot_template")
        # Only the items somebody has actually worn need naming, and which
        # those are is the module's answer, not a guess here.
        wanted = recap.wanted_items(equips)
        items = []
        if wanted:
            iholes = ", ".join(["%s"] * len(wanted))
            items = rd.rows(_RECAP_ITEMS.format(holes=iholes),  # noqa: S608
                            tuple(wanted), what="item_template")
        # THE CLOCK (realmread): stale and stalled are judged against
        # the database's NOW(), the clock updated_at was stamped on.
        db_now = rd.db_now()
    return {"run_rows": runs, "event_rows": equips, "death_rows": deaths,
            "snapshot_rows": snaps, "instance_rows": instances,
            "encounter_rows": encounters,
            "board_encounter_rows": board_encounters, "loot_rows": loot,
            "char_rows": chars, "equipped_rows": worn,
            "skill_rows": skills,
            "item_rows": items, "board_map": board, "now": db_now}


# --- the current-goal banner (tracker-8787de2d) -----------------------------------
#
# WHY THIS FETCH IS ALL GUARDS. Every table below except `instance` and
# `characters` is created by the in-world module, across migrations that land
# weeks apart, and the two realms this image serves run different worldserver
# builds. So a read here can fail two ways and both have already taken a tab
# down in production:
#
#   1146 missing TABLE   - what turned the whole Achievements tab into a 503
#                          on the live realm (tracker-ad69e9f0): it has overseer_event
#                          but no overseer_death.
#   1054 missing COLUMN  - the same class of failure one level down, and the
#                          nastier one, because MySQL fails a SELECT naming an
#                          absent column WHOLE. tracker-fe6d9b7e is the worked
#                          example: adding `travel_npc` to one query stopped
#                          the family questing on every older world, silently,
#                          for a feature they had nothing to do with.
#
# This banner reads the NEWEST columns in the schema - dungeon_runs_wanted,
# dungeon_runs_done, campaign_id, run_number, outcome and members all arrived
# on 2026-09-02 - so it is the single most likely thing in this file to meet a
# world that predates them. Each read therefore falls back to the columns that
# have always existed rather than raising, and agenda.build_agenda is written
# to say less when it is handed less.
_ROSTER_FULL = (
    "SELECT name, family, enabled, `lead`, job, drive_quest, travel_npc, learn_skill, "
    "dungeon_runs_wanted, dungeon_runs_done FROM overseer_roster"
)
# The lead column is back-quoted because it is a reserved word in MySQL 8; an
# unquoted one is a syntax error, not a missing column, so no schema fallback
# below would catch it - it would take the whole banner out on every world.
_ROSTER_OLD = "SELECT name, enabled, `lead` FROM overseer_roster"

_RUNS_FULL = (
    "SELECT id, leader_name, map_id, state, started_at, ended_at, "
    "ended_reason, campaign_id, run_number, outcome, members "
    "FROM overseer_dungeon_run ORDER BY started_at DESC LIMIT 200"
)
_RUNS_OLD = (
    "SELECT id, leader_name, map_id, state, started_at, ended_at, ended_reason "
    "FROM overseer_dungeon_run ORDER BY started_at DESC LIMIT 200"
)

# The lockout the family is BOUND to, which is the only way to find the right
# `instance` row: several may exist for one map, and the bind is what says
# which one is theirs. Every join here is on an integer or on characters.name,
# which is utf8mb4_bin and so outranks any collation it meets - the 1267 trap
# tracker-9441cf48 documents needs two overseer tables to bite, and there are none
# in this statement.
_INSTANCE_SQL = (
    "SELECT DISTINCT i.id, i.map, i.completedEncounters, i.resettime "
    "FROM instance i "
    "JOIN character_instance ci ON ci.instance = i.id "
    "JOIN characters c ON c.guid = ci.guid "
    "WHERE c.name IN (%s)"
)


# THE NEWEST EVENT OF EACH KIND, grouped per (character, kind) and folded to
# per kind in Python (#1333). Grouping by kind alone cannot use an index: a
# family's names are an IN range, so MySQL walked a whole kind index - every
# family's rows - for each agenda read (about 170 ms of it on a live realm
# with 60k events). Grouped by (character_name, kind), MAX(last_seen) is a
# loose index scan of the bridge's idx_character_kind_last_seen, a few hundred
# index entries. Without that index (a realm whose bridge has not started
# since) it is the same scan as before, so the answer never depends on it.
# S608: `holes` is a run of placeholders sized by the roster, and every VALUE
# is bound by the driver.
_EVENT_NEWEST_SQL = (
    "SELECT character_name, kind, MAX(last_seen) AS last_seen "
    "FROM overseer_event WHERE character_name IN ({holes}) "
    "GROUP BY character_name, kind"
)


def _newest_per_kind(rows) -> list[dict]:
    """{kind, last_seen} per kind, the newest of any member's: the rows the
    old GROUP BY kind statement returned, from _EVENT_NEWEST_SQL's."""
    newest: dict = {}
    for row in rows:
        kind, seen = row.get("kind"), row.get("last_seen")
        if kind not in newest or (
            seen is not None
            and (newest[kind] is None or seen > newest[kind])
        ):
            newest[kind] = seen
    return [{"kind": kind, "last_seen": seen} for kind, seen in newest.items()]


def _leader_now(name: str | None):
    """nowstatus.compose's reading of one character, the sentence the wall and
    /api/v2/roster print for it; None when it cannot be read."""
    if not name:
        return None
    try:
        facts = fetch_now_facts([name])
        if facts is False:
            return None
        with realmread.Session(_connect) as rd:
            reading = v2_presence.of(rd, [name]).get(name) or {}
    except Exception:
        log.exception("agenda: %s's reading could not be taken", name)
        return None
    life = reading.get("life")
    member = {
        "present": bool(reading.get("online")),
        "condition": "dead" if life in ("dead", "ghost") else "ok",
        "combat": False,
        "life": life,
    }
    now = nowstatus.compose(member, (facts or {}).get(name), None)
    # The roster's re-read of an Idle member (#2192): one function words it.
    with realmread.Session(_connect) as rd:
        return v2_members.reread_idle(rd, name, now)


def _fetch_agenda(names=None) -> dict:
    """Everything the current-goal banner reads, in one connection.

    Not subject to the 60s snapshot freshness rule, and deliberately so: an
    aim is SAVED state. It still answers "what were they trying to do" for a
    family who logged out an hour ago, which is a good part of the reason to
    look at all.

    Names come from the roster table through _family_scope, or from bonds via
    family.roster(), never from the request, so every roster clause is a
    fixed IN list with no user input in it.
    """
    names = family.roster() if names is None else names
    holes = ", ".join(["%s"] * len(names))
    with realmread.Session(_connect) as rd:
        roster_rows = rd.rows(_ROSTER_FULL, (), fallback=_ROSTER_OLD,
                              what="overseer_roster")
        run_rows = rd.rows(_RUNS_FULL, (), fallback=_RUNS_OLD,
                           what="overseer_dungeon_run")
        goal_rows = rd.rows(
            "SELECT character_name, kind, skill_name, target, status, "
            "channel_id, last_report, created_at, quest_id "
            "FROM overseer_goal ORDER BY created_at DESC LIMIT 200",
            (), what="overseer_goal")
        trade_rows = rd.rows(
            "SELECT character_name, verb, skill_name, reason, status, "
            "decided_at FROM overseer_trade ORDER BY decided_at DESC "
            "LIMIT 200",
            (), what="overseer_trade")
        # ONE ROW PER EVENT KIND, not the feed. The banner asks the event
        # table exactly one question - when did anything last actually
        # happen - and grouping in SQL answers it in a hundred rows instead
        # of ten thousand; _newest_per_kind folds those to one per kind.
        event_rows = _newest_per_kind(rd.rows(
            _EVENT_NEWEST_SQL.format(holes=holes),
            tuple(names), what="overseer_event"))
        # THE NEWEST BOSS CREDIT, fed in as one more event row (agenda.BOSS_KIND).
        # A campaign repeating one dungeon writes no quest, level or equip, and
        # the encounter credit in the run's event log is its only progress. Only
        # `boss` rows are read, so phase changes and dc_on cannot reset a stall.
        # created_at is compared with `now` the way last_seen above is.
        event_rows = [*event_rows, *rd.rows(
            "SELECT kind, created_at AS last_seen, detail "  # noqa: S608
            f"FROM overseer_dungeon_run_event WHERE leader_name IN ({holes}) "
            "AND kind = 'boss' ORDER BY id DESC LIMIT 1",
            tuple(names), what="overseer_dungeon_run_event")]
        instance_rows = rd.rows(_INSTANCE_SQL % holes, tuple(names),
                                what="instance")
        # Who sits out the runs to craft (standin.py), so the banner says so
        # instead of calling the family split.
        standin_rows = rd.rows(
            "SELECT family, out_name, in_name, seat FROM overseer_family_standin",
            (), what="overseer_family_standin")
        # The quests anything is aimed at, named. Looked up after the rows
        # are in hand rather than joined, because acore_world is a second
        # schema and the ids are a handful.
        wanted = {int(r["drive_quest"]) for r in roster_rows
                  if int(r.get("drive_quest") or 0)}
        wanted |= {int(r["quest_id"]) for r in goal_rows
                   if int(r.get("quest_id") or 0)}
        quest_titles = {}
        if wanted:
            qholes = ", ".join(["%s"] * len(wanted))
            title_rows = rd.must(
                "SELECT ID, LogTitle FROM acore_world.quest_template "  # noqa: S608
                f"WHERE ID IN ({qholes})",
                tuple(sorted(wanted)),
            )
            quest_titles = {int(r["ID"]): r["LogTitle"]
                            for r in title_rows}
        # The creatures numeric travel aims walk to, named the same way: an
        # aim at entry 8122 reads as the creature, never a bare id.
        creatures = _creature_names(
            lambda sql, params: rd.rows(sql, params, what="creature names"),
            [r.get("travel_npc") for r in roster_rows],
        )
        # The campaign queue's pending rows (#2796): the banner reads the
        # campaign's state off its own family's, so a queued entry waiting to
        # start is not said as a finished campaign. A realm whose bridge has
        # not made the table reads [] and the leader's counter decides alone.
        queue_rows = rd.rows(campaignqueue.SELECT_PENDING_SQL, (),
                             what=campaignqueue.TABLE)
        db_now = rd.db_now()
    return {"roster_rows": roster_rows, "run_rows": run_rows,
            "instance_rows": instance_rows, "goal_rows": goal_rows,
            "trade_rows": trade_rows, "event_rows": event_rows,
            "quest_titles": quest_titles, "creatures": creatures,
            "standin_rows": standin_rows, "queue_rows": queue_rows,
            "now": db_now}


def _fetch_streams() -> list:
    """Every stream row, with clocks as epoch seconds.

    UNIX_TIMESTAMP in SQL rather than Python datetime arithmetic: the bridge
    and MySQL do not necessarily agree on timezone, and a stream torn down an
    hour early because of it would be a maddening bug to chase.
    """
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT `character`, mode, state, detail, delivery,"
            "       UNIX_TIMESTAMP(last_seen) AS last_seen_seconds,"
            "       UNIX_TIMESTAMP(requested_at) AS requested_seconds"
            " FROM overseer_stream"
        )
        return list(cur.fetchall())


_SPECTATE_RECOVER_LOCK = threading.Lock()


def _watcher_stream_row(rows: list) -> dict | None:
    for r in rows:
        if director.is_watcher(str(r.get("character") or "")):
            return r
    return None


def _read_watcher_stream() -> dict | None:
    try:
        return _watcher_stream_row(_fetch_streams())
    except pymysql.err.MySQLError as exc:
        if exc.args and exc.args[0] == 1146:
            return None
        log.exception("spectate: could not read watcher stream state")
        return None
    except AttributeError:
        if not callable(getattr(pymysql, "connect", None)):
            return None
        raise


def _request_stream(name: str, mode: str) -> None:
    """Ask for a client. REPLACE, so re-watching a character that ended
    earlier reuses its row rather than colliding on the primary key."""
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            "REPLACE INTO overseer_stream"
            " (`character`, mode, state, detail, delivery, last_seen, requested_at)"
            " VALUES (%s, %s, 'requested', NULL, NULL, NOW(), NOW())",
            (name, mode),
        )


def _touch_stream(name: str) -> None:
    """The heartbeat. The ONLY thing keeping a client alive."""
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE overseer_stream SET last_seen = NOW()"
            " WHERE `character` = %s AND state IN ('requested','starting','live')",
            (name,),
        )


def _stop_stream(name: str) -> None:
    """Ask for teardown. The agent moves it to 'ended' when the client is
    actually gone - this only ever says 'stop', never 'stopped'."""
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE overseer_stream SET state = 'stopping'"
            " WHERE `character` = %s AND state IN ('requested','starting','live')",
            (name,),
        )


def stream_expire(rows: list, now_seconds: float) -> list:
    """Move every stale row to 'stopping'. Returns the names expired.

    THE SWEEP IS THE WHOLE LIFECYCLE. A viewer who closed the tab sends
    nothing again, so their own silence cannot end anything - this runs on
    the server's own timer (sweep_quiet_streams), and on every watch read
    and every watch POST as well.
    """
    stale = [r["character"] for r in rows if stream.is_stale(r, now_seconds)]
    if not stale:
        return []
    marks = ", ".join(["%s"] * len(stale))
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            "UPDATE overseer_stream SET state = 'stopping',"  # noqa: S608 - placeholders from a COUNT, values bound
            " detail = 'nobody was watching', last_seen = NOW()"
            " WHERE `character` IN (%s)" % marks,
            tuple(stale),
        )
    return stale


# How often the server sweeps on its own. A quiet watch is stale after
# stream.STALE_AFTER_SECONDS, so on this cadence it lives at most one beat
# longer than that.
STREAM_SWEEP_SECONDS = stream.HEARTBEAT_SECONDS


def sweep_quiet_streams(clock=time.time) -> list:
    """Expire every stream nobody is watching. Returns the names expired.

    The same read and the same write GET /api/watch makes on every read, run
    by the server itself, because nothing polls that endpoint any more. Holds a
    non-blocking MySQL GET_LOCK so only one replica sweeps at a time.
    """
    try:
        with _mysql_lock(_STREAM_SWEEP_DB_LOCK, timeout=0):
            expired = stream_expire(_fetch_streams(), clock())
            if expired:
                log.info("stream: expiring %d stale row(s): %s",
                         len(expired), ", ".join(expired))
            return expired
    except LockNotAcquiredError:
        return []


def _sweep_until(stop: threading.Event, every: float, sweep,
                 failed: str = "stream sweep failed") -> None:
    while not stop.wait(every):
        try:
            sweep()
        except Exception:
            # Never fatal: the next tick tries again, and a database that is
            # down is already a 503 everywhere else.
            log.exception(failed)


def start_stream_sweeper(every: float = STREAM_SWEEP_SECONDS, sweep=None,
                         stop: threading.Event | None = None) -> threading.Thread:
    """Run `sweep` (sweep_quiet_streams) every `every` seconds on a daemon
    thread until `stop` is set, which in the server is never."""
    thread = threading.Thread(
        target=_sweep_until,
        args=(stop or threading.Event(), every, sweep or sweep_quiet_streams),
        name="stream-sweep", daemon=True)
    thread.start()
    return thread


# --- the clip ledger (clipledger.py) ------------------------------------
#
# WHY THIS LOOP HOSTS THE SCAN. It already runs on a timer, already holds the
# database, already creates the sibling table the stream agent polls
# (overseer_stream), and the reads the scan needs (the Chronicle's events and
# runs, the guild-joined loot rows, the families and their guilds) all live in
# this process. The bridge tick has none of those helpers.
CLIP_SCAN_SECONDS = 60

# The directory the stream agent's saved clips live in. Uploads write it and
# expiry deletes from it; it is not mounted read-only. Unset or missing means
# no clips: the shelf is empty and nothing errors.
CLIPS_DIR = os.environ.get("CLIPS_DIR", "")
CLIPS_PREFIX = "/clips/"

# The ONLY way a request's name reaches a file: as a bound value here. The
# path that is opened is built from the file_name this row gives back.
_CLIP_FILE_SQL = (
    "SELECT file_name FROM overseer_clip"
    " WHERE file_name = %s AND state = 'ready' LIMIT 1"
)

# Loot is held until its equip is seen or the wait runs out, and a clip can be
# cut only inside the agent's buffer, so rows older than this are never needed.
_CLIP_LOOT_MINUTES = 20

_CLIP_LOOT_SQL = (
    "SELECT e.id, e.character_name, e.kind, e.subject_id, e.subject_name, "
    "e.subject_quality, e.item_guid, e.map, e.first_seen, g.name AS guild "
    "FROM overseer_event e "
    "LEFT JOIN characters c ON c.name = e.character_name "
    "LEFT JOIN guild_member gm ON gm.guid = c.guid "
    "LEFT JOIN guild g ON g.guildid = gm.guildid "
    "WHERE e.kind IN ('item_loot', 'item_equip') "
    "AND e.first_seen >= NOW() - INTERVAL %s MINUTE "
    "ORDER BY e.first_seen ASC LIMIT 2000"
)

# THE NARROW CANDIDATE READS. What might earn a clip right now is read from the
# recent window only, never from the Chronicle's history: that fetch keeps the
# OLDEST 20000 rows, so once history grows it would miss new events. History is
# read afterwards, and only to decide whether a candidate is a first.
_CLIP_EVENT_SQL = (
    "SELECT id, character_name, kind, subject_id, subject_name, level, map, "
    "first_seen FROM overseer_event "
    "WHERE (kind = 'boss_kill' OR (kind = 'level_up' AND level = 60)) "
    "AND character_name IN ({holes}) "
    "AND first_seen >= NOW() - INTERVAL %s MINUTE "
    "ORDER BY first_seen ASC LIMIT 500"
)
_CLIP_RUN_SQL = (
    "SELECT id, leader_name, map_id, state, started_at, "
    "last_progress_at, ended_at, ended_reason "
    "FROM overseer_dungeon_run WHERE leader_name IN ({holes}) "
    "AND ended_at >= NOW() - INTERVAL %s MINUTE "
    "ORDER BY ended_at DESC LIMIT 50"
)
# Runs still in progress: an event inside one takes its view from that run.
_CLIP_OPEN_RUN_SQL = (
    "SELECT id, leader_name, map_id, state, started_at, "
    "last_progress_at, ended_at, ended_reason "
    "FROM overseer_dungeon_run WHERE leader_name IN ({holes}) "
    "AND ended_at IS NULL ORDER BY started_at DESC LIMIT 50"
)
# Ledger keys worth checking for a repeat: an event is skipped once its window
# starts past the agent's buffer, so older keys cannot matter (INSERT IGNORE
# still guards the rest).
_CLIP_KEY_MINUTES = 30

# When the last scan that completed began, on this process's clock. None until
# one completes, so the first scan after a start looks back the full day. It is
# kept in memory only: a restart forgets it, which is the safe direction.
_clip_last_scan = None


def _clip_now() -> datetime:
    return datetime.now(timezone.utc)


def _cleared_run_cards(f: dict) -> list:
    """The Chronicle's assembled runs that cleared their dungeon, as the
    ledger reads them: map, dungeon, leader and when."""
    events = [e for e in f["event_rows"] if e["kind"] != "death"]
    first_worn = recap.first_equips(f["event_rows"])
    cards = []
    for card in achievements.assemble_runs(
        f["run_rows"], events, f["death_rows"], f["items"], f["icons"],
        f["boss_drops"], f["roster"], f["now"], first_worn, f["book"]):
        if card["cleared"] and card["at"]:
            cards.append({
                "map_id": card["map_id"], "dungeon": card["dungeon"],
                "leader": card["leader"], "members": card["members"],
                "at": datetime.strptime(card["at"], "%Y-%m-%dT%H:%M:%S"),
            })
    return cards


def _clip_path(name: str) -> str:
    """The family broadcast path a clip is cut from, or "" with no view."""
    return family.broadcast_path(name) if family.is_streamed(name) else ""


def _clip_view_read(name: str, path: str = "") -> str:
    """The liveness read of a tier's stream path for the suppression log line:
    how long ago the cutter last polled it and how old its newest segment is.
    A tier with no streamed path is read on the path it would broadcast on."""
    path = path or family.broadcast_path(name)
    if not path:
        return "no broadcast path"
    now = time.time()
    with _VIEW_SEEN_LOCK:
        seen = _VIEW_SEEN.get(path)
        segment = _VIEW_SEGMENT.get(path)
    return "poll %s, segment %s" % (
        "never" if seen is None else "%ds ago" % (now - seen),
        "unknown" if segment is None else "%ds old" % (now - segment),
    )


def _clip_view_live(name: str, path: str) -> bool:
    """Is this streamed view live, by the cutter's last poll of its path and
    the age of its newest segment? The rule is clipledger.view_live."""
    with _VIEW_SEEN_LOCK:
        seen = _VIEW_SEEN.get(path)
        segment = _VIEW_SEGMENT.get(path)
    return clipledger.view_live(seen, segment, time.time())


def _clip_who() -> tuple:
    """(roster names across the families, family guild names, the families)."""
    families = FAMILIES.families()
    roster = [n for names in families.values() for n in names]
    return roster, [g["name"] for g in FAMILIES.guilds()], families


def _read_clip_candidates(roster: list, minutes: int = _CLIP_LOOT_MINUTES) -> dict:
    """Recent loot and equips, boss kills, level 60s and ended runs: one narrow
    read each, bounded to the recent window."""
    holes = ", ".join(["%s"] * len(roster))
    names = tuple(roster)
    with realmread.Session(_connect) as rd:
        loot_rows = rd.rows(_CLIP_LOOT_SQL, (minutes,), what="clip loot")
        event_rows = rd.rows(
            _CLIP_EVENT_SQL.format(holes=holes),  # noqa: S608 - placeholders from a COUNT, values bound
            (*names, minutes),
            what="clip events",
        )
        try:
            run_rows = rd.must(
                _CLIP_RUN_SQL.format(holes=holes),  # noqa: S608 - placeholders from a COUNT, values bound
                (*names, minutes),
            )
            open_run_rows = rd.must(
                _CLIP_OPEN_RUN_SQL.format(holes=holes),  # noqa: S608 - placeholders from a COUNT, values bound
                names,
            )
        except realmread.Gap as gap:
            if gap.code != realmread.MISSING_TABLE:
                raise
            run_rows, open_run_rows = [], []
        now = rd.db_now()
    return {
        "loot_rows": loot_rows,
        "event_rows": event_rows,
        "run_rows": run_rows,
        "open_run_rows": open_run_rows,
        "now": now,
    }


def _read_clip_history(roster: list, maps) -> dict:
    """The history that decides whether a candidate is a first: the family's
    runs and events on the candidates' dungeon maps only (#2251). A first
    clear is per map and family, and a run's card binds only events on its
    own map, so nothing off these maps can change the decision; the whole
    Chronicle read cost about 0.6 s a tick and, capped at its oldest 20,000
    events, held none of a recent run on a busy realm."""
    f = _fetch_achievements(roster, maps)
    return {"event_rows": f["event_rows"], "cleared_runs": _cleared_run_cards(f)}


# The rows that decide a boss first: boss kills only, for the roster and the
# bosses of this scan's candidates, oldest first. A read that fills the cap
# decides nothing (see scan_clips).
_CLIP_BOSS_CAP = 5000
_CLIP_BOSS_SQL = (
    "SELECT character_name, kind, subject_id, subject_name, map, first_seen "
    "FROM overseer_event WHERE kind = 'boss_kill' "
    "AND character_name IN ({names}) AND subject_id IN ({subjects}) "
    "ORDER BY first_seen ASC LIMIT %s"
)


def _read_boss_kills(roster: list, subjects: list) -> list:
    """Every boss kill of `roster` on `subjects`, oldest first, up to the cap."""
    sql = _CLIP_BOSS_SQL.format(  # noqa: S608 - placeholders from a COUNT, values bound
        names=", ".join(["%s"] * len(roster)),
        subjects=", ".join(["%s"] * len(subjects)),
    )
    with realmread.Session(_connect) as rd:
        return rd.rows(
            sql, (*roster, *subjects, _CLIP_BOSS_CAP), what="clip boss kills"
        )


# Clears are decided by a credited final-boss kill joined to the run it landed
# in. This read is independent of the Chronicle's 20,000 events and 500 runs.
_CLIP_CLEAR_CAP = 5000
_CLIP_CLEAR_SQL = (
    "SELECT e.map AS map_id, e.character_name, e.subject_id, "
    "e.first_seen AS at, r.leader_name AS leader, r.id AS run_id "
    "FROM overseer_event e JOIN overseer_dungeon_run r "
    "ON r.map_id = e.map AND e.first_seen >= r.started_at "
    "AND (r.ended_at IS NULL OR e.first_seen <= r.ended_at) "
    "WHERE e.kind = 'boss_kill' AND e.character_name IN ({members}) "
    "AND r.leader_name COLLATE utf8mb4_unicode_ci IN ({leaders}) "
    "AND e.map IN ({maps}) "
    "AND e.subject_id IN ({bosses}) ORDER BY e.first_seen ASC LIMIT %s"
)


# The completed run records its door; open runs and older rows name it in
# their timeline (campaignplan.RUNS_SQL_TIMELINE, bridge._DOOR_RUN_SQL).
_CLIP_CLEAR_PORTAL_EVENT = (
    "(SELECT e.portal FROM overseer_dungeon_run_event e WHERE e.run_id = r.id "
    "AND e.portal <> _utf8mb4'' COLLATE utf8mb4_unicode_ci ORDER BY e.id LIMIT 1)"
)
_CLIP_CLEAR_PORTALS_SQL = (
    "SELECT r.id, COALESCE(NULLIF(r.portal_keyword COLLATE utf8mb4_unicode_ci, "  # noqa: S608 - markers contain no user input
    "_utf8mb4'' COLLATE utf8mb4_unicode_ci), " + _CLIP_CLEAR_PORTAL_EVENT
    + ") AS portal_keyword FROM overseer_dungeon_run r WHERE r.id IN ({ids})"
)
_CLIP_CLEAR_PORTALS_TIMELINE_SQL = (
    "SELECT r.id, " + _CLIP_CLEAR_PORTAL_EVENT  # noqa: S608 - markers contain no user input
    + " AS portal_keyword FROM overseer_dungeon_run r WHERE r.id IN ({ids})"
)


def _clip_clear_portals(rd, rows) -> dict:
    run_ids = sorted({int(row["run_id"]) for row in rows
                      if int(row["map_id"]) in v2_run.WING_ENCOUNTERS})
    if not run_ids:
        return {}
    ids = ", ".join(["%s"] * len(run_ids))
    portals = rd.rows(
        _CLIP_CLEAR_PORTALS_SQL.format(ids=ids), tuple(run_ids),
        fallback=_CLIP_CLEAR_PORTALS_TIMELINE_SQL.format(ids=ids),
        what="clip clear run portals",
    )
    return {int(row["id"]): str(row.get("portal_keyword") or "") for row in portals}


def _clip_clear_matches_wing(row, portals) -> bool:
    map_id = int(row["map_id"])
    if map_id not in v2_run.WING_ENCOUNTERS:
        return True
    keyword = portals.get(int(row["run_id"]), "")
    _ids, final = v2_run.wing_encounters(map_id, keyword)
    return final is not None and final == int(row["subject_id"])


def _read_clip_clears(roster: list, maps, families: dict) -> list | None:
    """All credited final-boss kills matched to same-family runs.

    None means the deciding read filled its cap, so this scan must write no
    clear. Shared-map kills must match the recorded door's final boss; other
    final bosses reuse the encounter order already used by run cards.
    """
    maps = sorted({int(map_id) for map_id in maps})
    if not maps:
        return []
    family_of = {
        str(member): str(family)
        for family, members in families.items()
        for member in members
    }
    final_bosses = {}
    with realmread.Session(_connect) as rd:
        for map_id in maps:
            wings = v2_run.WING_ENCOUNTERS.get(map_id)
            if wings:
                final_bosses[map_id] = {final for _ids, final in wings.values()}
                continue
            bosses = v2_run._boss_creatures(rd, map_id)
            if bosses:
                final_bosses[map_id] = {int(bosses[-1][0])}
        if not final_bosses:
            return []
        subjects = sorted({entry for bosses in final_bosses.values() for entry in bosses})
        sql = _CLIP_CLEAR_SQL.format(
            members=", ".join(["%s"] * len(roster)),
            leaders=", ".join(["%s"] * len(roster)),
            maps=", ".join(["%s"] * len(final_bosses)),
            bosses=", ".join(["%s"] * len(subjects)),
        )
        rows = rd.rows(
            sql,
            (*roster, *roster, *sorted(final_bosses),
             *subjects, _CLIP_CLEAR_CAP),
            what="clip final-boss clears",
        )
        if len(rows) >= _CLIP_CLEAR_CAP:
            log.error(
                "clip final-boss clears read hit its cap of %d rows; "
                "no clear is written on this pass",
                _CLIP_CLEAR_CAP,
            )
            return None
        portals = _clip_clear_portals(rd, rows)
    return [
        {
            "map_id": int(row["map_id"]),
            "leader": str(row["leader"]),
            "at": row["at"],
            "dungeon": "",
        }
        for row in rows
        if int(row["subject_id"]) in final_bosses.get(int(row["map_id"]), ())
        and _clip_clear_matches_wing(row, portals)
        and family_of.get(str(row["character_name"]))
        and family_of.get(str(row["character_name"]))
        == family_of.get(str(row["leader"]))
    ]


_CLIP_SHELF_SQL = (
    "SELECT id, kind, `character`, event_key, event_at, state, file_name, detail"
    " FROM overseer_clip"
    " WHERE state = 'ready' AND file_name IS NOT NULL"
    " ORDER BY event_at DESC, id DESC LIMIT %s"
)

_CLIP_MISSED_SQL = (
    "SELECT state, event_at FROM overseer_clip"
    " WHERE state IN ('no_view', 'failed') AND event_at IS NOT NULL"
    " ORDER BY event_at DESC, id DESC LIMIT %s"
)

# What the shelf adds to a loot clip: the item, its quality and display id (the
# icon is that id looked up in ITEMS.icons, as the Inventory view does), the
# map and zone it dropped in, and when. The run is the dungeon run open on that
# map at that time, matched in clipledger.run_at from a second read: the two
# overseer tables sit in different collation groups, so no statement joins them
# (tests/test_collation_split.py). A realm without overseer_dungeon_run gets no
# run, and the context names the dungeon alone.
_CLIP_FACTS_SQL = (
    "SELECT e.id AS event_id, e.subject_id, e.subject_quality, e.map, e.zone,"
    " e.first_seen, it.displayid"
    " FROM overseer_event e"
    " LEFT JOIN acore_world.item_template it ON it.entry = e.subject_id"
    " WHERE e.id IN ({holes})"
)
_CLIP_FACT_RUNS_SQL = (
    "SELECT id, map_id, started_at, ended_at FROM overseer_dungeon_run"
    " WHERE map_id IN ({holes}) AND (ended_at IS NULL OR ended_at >= %s)"
    " ORDER BY started_at DESC LIMIT 500"
)


def clip_shelf(ctx) -> dict:
    """The saved clip shelf /api/clips serves, as one public read.

    Ready rows with a file, newest first, the missed moments, and the
    loot facts a loot clip carries. The route and the v3 clips page
    share this read, so the ledger rules are decided once and no
    caller reaches into a private handler or copies a query.
    """
    rows = ctx.read.rows(_CLIP_SHELF_SQL, (clipledger.SHELF_LIMIT,),
                         what="the clip shelf")
    lost = ctx.read.rows(_CLIP_MISSED_SQL, (clipledger.MISSED_LIMIT,),
                         what="the clip shelf")
    ids = clipledger.loot_event_ids(rows)
    facts = {}
    if ids:
        holes = ", ".join(["%s"] * len(ids))
        fact_rows = ctx.read.rows(
            _CLIP_FACTS_SQL.format(holes=holes),  # noqa: S608 - placeholders only
            tuple(ids),
            what="the clip shelf items")
        maps = sorted({r["map"] for r in fact_rows if r.get("map") is not None})
        firsts = [r["first_seen"] for r in fact_rows if r.get("first_seen")]
        runs = (ctx.read.rows(
            _CLIP_FACT_RUNS_SQL.format(  # noqa: S608 - placeholders only
                holes=", ".join(["%s"] * len(maps))),
            (*maps, min(firsts)),
            what="the clip shelf runs") if maps and firsts else [])
        facts = clipledger.loot_facts(
            fact_rows, ITEMS.icons, achievements.MAP_NAMES,
            ZONE_NAMES, runs)
    root = _clips_root()
    posters = {r["file_name"] for r in rows if root and r.get("file_name")
               and clipcutter.poster_name(r["file_name"])
               and os.path.isfile(os.path.join(
                   root, clipcutter.poster_name(r["file_name"])))}
    return clipledger.shelf([*rows, *lost], facts, posters)

_LEDGER_DOWN = object()


def _ready_clip_path(name: str):
    """The path of the ready clip whose ledger file_name is `name`, or "" for
    anything else (no directory, no ready row, a stored name that is not one
    plain file name, a file outside the directory). _LEDGER_DOWN when the
    ledger cannot be read."""
    root = os.path.realpath(CLIPS_DIR) if CLIPS_DIR else ""
    if not root or not os.path.isdir(root):
        return ""
    # A poster is asked by its own name and judged by its video's row: the
    # ledger holds the MP4, and only a ready clip's frame is ever served.
    poster = name.endswith(".jpg")
    asked = name[:-4] + ".mp4" if poster else name
    try:
        with realmread.Session(_connect) as rd:
            rows = rd.rows(_CLIP_FILE_SQL, (asked,), what="a clip file")
    except (pymysql.err.MySQLError, OSError):
        # What a ledger read raises: the driver's errors (the same class the
        # rest of this file catches) and a refused or dropped connection. A
        # programming error is not caught, so it surfaces.
        log.exception("clip ledger read failed")
        return _LEDGER_DOWN
    stored = (rows[0].get("file_name") or "") if rows else ""
    if not stored or stored != os.path.basename(stored) or stored.startswith("."):
        return ""
    if poster:
        stored = clipcutter.poster_name(stored) or ""
        if not stored:
            return ""
    full = os.path.realpath(os.path.join(root, stored))
    return full if full.startswith(root + os.sep) and os.path.isfile(full) else ""


def _ensure_clip_store() -> None:
    """Create overseer_clip if it is missing. Idempotent."""
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(clipledger.DDL)


_CLIP_INSERT = (
    "INSERT IGNORE INTO overseer_clip"
    " (kind, `character`, stream_path, event_key, event_at, window_start,"
    "  window_end, state, detail)"
    " VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)"
)
_CLIP_EXPIRE = (
    "UPDATE overseer_clip SET state = 'expired', detail = "
    "CONCAT_WS('; ', NULLIF(detail, ''), NULLIF(%s, ''))"
    " WHERE id = %s AND state = 'ready'"
)


def scan_clips() -> dict:
    """One pass: write a row for each new trigger, then mark retention.

    Safe to run any number of times and across restarts: event_key is unique
    and INSERT IGNORE drops a repeat. Nothing is ever deleted here. The table
    is created here too, so a database that was down at start-up costs one
    failed tick, not a scanner that fails until the process restarts.
    """
    global _clip_last_scan
    began = _clip_now()
    horizon = clipledger.scan_horizon(began, _clip_last_scan)
    # Whole minutes, rounded up, so the reads never cover less than the horizon.
    minutes = -(-int(horizon.total_seconds()) // 60)
    _ensure_clip_store()
    roster, guilds, families = _clip_who()
    if not roster:
        _clip_last_scan = began
        return {"written": 0, "expired": 0}  # IN () is not valid SQL
    found = _read_clip_candidates(roster, minutes)
    events = list(found["event_rows"])
    cleared = []
    # History is needed only to decide a boss or dungeon first.
    if found["run_rows"] or any(e["kind"] == "boss_kill" for e in events):
        maps = {r["map_id"] for r in found["run_rows"]} | {
            r["map_id"] for r in found.get("open_run_rows", [])
        } | {
            e["map"] for e in events
            if e["kind"] == "boss_kill" and e.get("map") is not None
        }
        history = _read_clip_history(roster, maps)
        # The history read selects no id, so rows are matched on what they
        # say: who, what kind, which subject, and when.
        def natural(e):
            return (e["character_name"], e["kind"], e["subject_id"], e["first_seen"])

        have = {natural(e) for e in history["event_rows"]}
        events = history["event_rows"] + [e for e in events if natural(e) not in have]
        cleared = _read_clip_clears(roster, maps, families) or []
        # The capped history never decides a boss first. The narrow read does.
        subjects = sorted({e["subject_id"] for e in found["event_rows"]
                           if e["kind"] == "boss_kill"})
        events = [e for e in events if e["kind"] != "boss_kill"]
        if subjects:
            boss = _read_boss_kills(roster, subjects)
            if len(boss) >= _CLIP_BOSS_CAP:
                log.error("clip boss kills read hit its cap of %d rows;"
                          " no boss first is written on this pass",
                          _CLIP_BOSS_CAP)
            else:
                have = {natural(e) for e in boss}
                events += boss + [e for e in found["event_rows"]
                                  if e["kind"] == "boss_kill"
                                  and natural(e) not in have]
    with _connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT event_key FROM overseer_clip"
            " WHERE created_at >= NOW() - INTERVAL %s MINUTE",
            (max(_CLIP_KEY_MINUTES, minutes),),
        )
        keys = [r["event_key"] for r in cur.fetchall()]
        planned = clipledger.plan_requests(
            loot_rows=found["loot_rows"],
            event_rows=events,
            cleared_runs=cleared,
            family_guilds=guilds,
            roster=roster,
            now=found["now"],
            existing_keys=keys,
            path_of=_clip_path,
            runs=list(found["run_rows"]) + list(found.get("open_run_rows", [])),
            families=families,
            late_horizon=horizon,
            live_of=_clip_view_live,
        )
        for row in planned:
            if row["state"] == "no_view":
                log.info("%s", clipledger.suppression_line(row, _clip_view_read))
            cur.execute(_CLIP_INSERT, (
                row["kind"], row["character"], row["stream_path"],
                row["event_key"], row["event_at"], row["window_start"],
                row["window_end"], row["state"], row["detail"]))
        cur.execute(
            "SELECT id, event_key, state, created_at FROM overseer_clip"
            " WHERE state = 'ready'")
        max_count, max_age, notes = eventclips.retention_caps(os.environ)
        for note in notes:
            log.info("%s", note)
        stale = clipledger.expired_reasons(
            cur.fetchall(), now=found["now"], max_age=max_age, max_count=max_count)
        if stale:
            cur.executemany(_CLIP_EXPIRE, [(why, i) for i, why in stale.items()])
        timed_out = clipledger.time_out(cur, now=found["now"])
    _clip_last_scan = began
    return {"written": len(planned), "expired": len(stale), "timed_out": timed_out}


def _clips_root() -> str:
    """The clip folder as a real path, or "" when it is unset or missing."""
    root = os.path.realpath(CLIPS_DIR) if CLIPS_DIR else ""
    return root if root and os.path.isdir(root) else ""


@contextlib.contextmanager
def _clip_cursor():
    with _connect() as conn, conn.cursor() as cur:
        yield cur


def _sweep_partial_uploads() -> int:
    root = _clips_root()
    return clipcutter.sweep_partials(root) if root else 0


def sweep_clips(*, sweep_partials: bool = True) -> dict:
    """The sweeps that hold whether or not any stream is live: a cutting row
    whose cutter went silent fails, and an expired row loses its file. Without
    a clip folder nothing is deleted and no row is marked. The partial uploads
    a dead process left are removed first: they need no database, so a
    database that is down does not keep them."""
    root = _clips_root()
    partial = clipcutter.sweep_partials(root) if (root and sweep_partials) else 0
    with _connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT NOW() AS now")
        timed_out = clipledger.time_out(cur, now=cur.fetchone()["now"])
        return {"timed_out": timed_out,
                "deleted": clipledger.delete_expired(cur, root) if root else 0,
                "partial": partial}


def clip_tick() -> dict:
    """One timer pass: partial uploads first (needs no database), then the
    DB-locked scan and DB sweeps, even when the scan fails.

    A pass that planned, expired, timed out or removed anything logs one line
    with its counts; a pass that did nothing logs nothing. Holds a non-blocking
    MySQL GET_LOCK so two replicas starting or ticking together never double-scan
    or double-delete clips.
    """
    partial = _sweep_partial_uploads()
    logged = False
    try:
        with _mysql_lock(_CLIP_SCAN_DB_LOCK, timeout=0):
            scan = None
            try:
                scan = scan_clips()
                return scan
            finally:
                raw = sweep_clips(sweep_partials=False)
                swept = dict(raw) if isinstance(raw, dict) else {}
                swept["partial"] = int(swept.get("partial") or 0) + partial
                logged = True
                line = clipledger.tick_line(scan, swept)
                if line:
                    log.info(line)
    except LockNotAcquiredError:
        line = clipledger.tick_line(None, {"partial": partial})
        if line:
            log.info(line)
        return {}
    except Exception:
        if not logged:
            line = clipledger.tick_line(None, {"partial": partial})
            if line:
                log.info(line)
        raise


def start_clip_scanner(every: float = CLIP_SCAN_SECONDS, scan=None,
                       stop: threading.Event | None = None) -> threading.Thread:
    """Run `scan` (clip_tick) every `every` seconds on a daemon thread."""
    thread = threading.Thread(
        target=_sweep_until,
        args=(stop or threading.Event(), every, scan or clip_tick,
              "clip scan failed"),
        name="clip-scan", daemon=True)
    thread.start()
    return thread


def _character_exists_by_name(name: str) -> bool:
    """A watch request for a character that does not exist should say so,
    not queue a client for nobody."""
    with _connect() as conn, conn.cursor() as cur:
        return _character_exists(cur, name)


def _character_exists(cur, name: str) -> bool:
    """Is this a real character at all (logged in or not)?

    The timeline and the chat box both outlive a logout - the module sweeps
    overseer_snapshot, but the thoughts remain - so presence in the snapshot
    is the wrong existence test. A name nobody ever rolled is a clean 404.
    """
    cur.execute("SELECT 1 AS found FROM characters WHERE name = %s", (name,))
    return cur.fetchone() is not None


def _fetch_thoughts(name: str, before: int | None, limit: int) -> tuple[list[dict], datetime] | None:
    """One page of thought rows plus the DATABASE clock, or None if no such character.

    The clock comes back with the rows on purpose: created_at is stamped by
    MySQL, so the "3m ago" labels must be computed against MySQL's now, not
    this pod's. Two static statements, picked by a branch - the cursor is a
    parameter, never string-built SQL.
    """
    conn = _connect()
    try:
        with conn.cursor() as cur:
            if not _character_exists(cur, name):
                return None
            if before is None:
                cur.execute(
                    "SELECT id, source, text, created_at FROM overseer_thought "
                    "WHERE character_name = %s ORDER BY id DESC LIMIT %s",
                    (name, limit),
                )
            else:
                cur.execute(
                    "SELECT id, source, text, created_at FROM overseer_thought "
                    "WHERE character_name = %s AND id < %s ORDER BY id DESC LIMIT %s",
                    (name, before, limit),
                )
            rows = list(cur.fetchall())
            cur.execute("SELECT NOW() AS db_now")
            return rows, cur.fetchone()["db_now"]
    finally:
        conn.close()


# One page of the party and raid feed. A council burst is a handful of lines;
# the page polls every few seconds, so twenty rows a read is never behind.
_CHAT_PARTY_PAGE = 20


def _fetch_chat_party(names: list[str], after: int) -> list[dict]:
    """Party and raid rows said by `names` since row `after`, oldest first.

    `names` is a roster from the database, never the request. The age comes
    from MySQL's own clock, the one that stamped created_at, so the page can
    drop a stale line without comparing two clocks.
    """
    if not names:
        return []
    holes = ", ".join(["%s"] * len(names))
    channels = ", ".join(["%s"] * len(partyvoice.CHANNELS))
    conn = _connect()
    try:
        with conn.cursor() as cur:
            # S608: `holes` and `channels` are placeholders only; every value
            # is bound by the driver.
            cur.execute(
                "SELECT id, sender_name, channel, text, created_at, "  # noqa: S608
                "TIMESTAMPDIFF(SECOND, created_at, NOW()) AS age_s "
                f"FROM overseer_chat WHERE channel IN ({channels}) "
                f"AND sender_name IN ({holes}) AND id > %s "
                "ORDER BY id LIMIT %s",
                (*partyvoice.CHANNELS, *names, after, _CHAT_PARTY_PAGE),
            )
            return list(cur.fetchall())
    finally:
        conn.close()


def _fetch_chat_newest() -> int:
    """The newest overseer_chat row id, 0 for an empty table."""
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(id), 0) AS newest FROM overseer_chat")
            return int(cur.fetchone()["newest"])
    finally:
        conn.close()


def _fetch_chat_grounding(name: str) -> dict | None:
    """Snapshot + personality + recent thoughts, or None if no such character.

    Same join as the bridge's _fetch_grounding (characters.guid is what
    mod_ollama_chat_personality keys on), widened with the vitals the panel
    already shows and the recent thoughts this feature adds. A character
    who exists but is not in the fresh snapshot comes back with
    snapshot_row None - logged out, not unknown.
    """
    conn = _connect()
    try:
        with conn.cursor() as cur:
            if not _character_exists(cur, name):
                return None
            cur.execute(
                "SELECT s.name, s.level, s.race, s.class, s.map_id, s.pos_x, s.pos_y, "
                "       s.health, s.max_health, s.in_combat, p.personality "
                "FROM overseer_snapshot s "
                "LEFT JOIN characters c ON c.name = s.name "
                "LEFT JOIN mod_ollama_chat_personality p ON p.guid = c.guid "
                "WHERE s.name = %s AND s.updated_at > NOW() - INTERVAL 60 SECOND",
                (name,),
            )
            snapshot_row = cur.fetchone()
            cur.execute(
                "SELECT id, source, text, created_at FROM overseer_thought "
                "WHERE character_name = %s ORDER BY id DESC LIMIT %s",
                (name, chat.RECENT_FOR_PROMPT),
            )
            return {"snapshot_row": snapshot_row, "recent": list(cur.fetchall())}
    finally:
        conn.close()


def _insert_thought(name: str, source: str, text: str) -> None:
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO overseer_thought (character_name, source, text) "
                "VALUES (%s, %s, %s)",
                (name, source, text[:chat.MAX_TEXT]),
            )
    finally:
        conn.close()


# WHO ASKED, for a row this process wrote. One constant rather than a literal
# at each call site: the decree console reads its own orders back by matching
# on it, and a second spelling would silently hand it an empty console while
# the orders themselves went through perfectly.
WEB_SOURCE = "web:overseer"


def _insert_command(name: str, command: str, source: str) -> int:
    """Queue a playerbot command exactly as the Discord path does.

    Same table, same shape, same worldserver poller - a directive typed on
    the web page must not travel a second, divergent road to the game.
    """
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO overseer_command (target_name, command, source) "
                "VALUES (%s, %s, %s)",
                (name, command, source),
            )
            return cur.lastrowid
    finally:
        conn.close()


def _ask_llm(prompt: str) -> str:
    # LLM_MODE=off raises here, before any request exists; see llmmode.
    llmmode.check()
    body = json.dumps({
        "model": LLM_MODEL,
        "messages": [
            # Reasoning models narrate before they answer and can burn the
            # whole budget thinking; ask for silence, disable thinking where
            # the backend honors the key (vLLM; ollama ignores it), and
            # budget enough that a backend which thinks anyway still reaches
            # the answer. chat.parse_reply takes the LAST object for the
            # same reason.
            {"role": "system", "content": "Answer with the JSON object only. No reasoning, no preamble."},
            {"role": "user", "content": prompt},
        ],
        "max_tokens": 1500,
        "temperature": 0.7,
        "chat_template_kwargs": {"enable_thinking": False},
    }).encode()
    # S310 on BOTH call sites: LLM_URL is a neutral HTTPS fallback or a
    # deployment-set URL, never request input, so a request cannot supply a
    # file:/custom-scheme path for this call.
    req = urllib.request.Request(  # noqa: S310
        LLM_URL, data=body, headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=LLM_TIMEOUT) as resp:  # noqa: S310
        data = json.load(resp)
    return data["choices"][0]["message"]["content"]


# The page is tailnet-only (reachable only over the tailnet), so there is
# deliberately NO auth layer on these endpoints:
# whoever can reach this port is already the Overseer. Every other guard -
# the name charset, the body bound, the command vocabulary gate in voice.py
# - holds regardless, because they protect the database and the game rather
# than the page.
# Latest-only, in memory, and deliberately not on disk or in the database.
# A frame is worth seconds; keeping history would need a cleanup job, and
# base64 in a TEXT column is how a table becomes unqueryable. Bounded by
# construction: one record per roster character, each capped at
# frames.MAX_FRAME_BYTES. Lost on restart, which is correct - a picture from
# before the process died is not evidence of anything now.
_FRAMES: dict = {}
_FRAMES_LOCK = threading.Lock()
# The name check above the store admits any 2-12 letters, not just the
# roster, so the "one per character" bound needs a ceiling of its own: past
# it the record that was last touched longest ago goes. Four times the
# streams that can run at once is more than any watch wall shows.
MAX_FRAMES = 4 * stream.MAX_CHANNELS
# Whether each streamed character's game client is in the world, as the client
# host's watchdog last reported it (clientstate.py). In memory for the same
# reasons as _FRAMES, bounded the same way.
_CLIENTS: dict = {}
_CLIENTS_LOCK = threading.Lock()


def _with_client_state(cards) -> None:
    """Give every streamed card in `cards` its `client` (clientstate.annotate)."""
    with _CLIENTS_LOCK:
        records = dict(_CLIENTS)
    clientstate.annotate(cards, records, time.time())
# The last time the cutter's poll named each stream path, epoch seconds: the
# only per-view clock a streamed view has. The poll names the views whose
# recorder is running, so this proves a running recorder, not a moving
# picture. Empty after a restart, so a streamed view reads no_frame until the
# next poll.
_VIEW_SEEN: dict = {}
_VIEW_SEEN_LOCK = threading.Lock()
# When the newest segment of each stream path's recording was written, epoch
# seconds, for the paths whose last poll carried an age (the poll time minus
# that age). Guarded by _VIEW_SEEN_LOCK and never holds a path _VIEW_SEEN does
# not: a poll that names a path with no age removes it, so a view never keeps
# a segment clock its capture side stopped reporting.
_VIEW_SEGMENT: dict = {}


# Where the page reaches the model-viewer cache. Also the value of the
# page's window.CONTENT_PATH, which the viewer appends its file paths to.
MODEL_PREFIX = "/modelviewer/"

# The operations app's files (index.html loads them) and how they are typed.
APP_PREFIX = "/app/"
_APP_DIR = os.path.realpath(os.path.join(HERE, "app"))
_APP_SEGMENT = re.compile(r"[a-z0-9_-]{1,64}")


def _app_file_kind(rel: str) -> str:
    """A served app file kind for a plain path, else "".

    Checked segment by segment (lower-case letters, digits, '-' and '_', no
    dots but the one before the extension), so no dot segment, hidden file or
    other kind of file can be named.
    """
    if len(rel) > 256:
        return ""
    stem, dot, ext = rel.rpartition(".")
    if not dot or ext not in _APP_TYPES:
        return ""
    if not all(_APP_SEGMENT.fullmatch(seg) for seg in stem.split("/")):
        return ""
    return ext

_APP_TYPES = {
    "js": "text/javascript; charset=utf-8",
    "css": "text/css; charset=utf-8",
    "woff2": "font/woff2",
}

# A file of the current build never changes under its name (see _app_file).
APP_IMMUTABLE = "public, max-age=31536000, immutable"
_APP_BUILD_SEGMENT = re.compile(r"[0-9a-f]{12}")


def _split_app_build(rel: str) -> tuple[str, str]:
    """("<build>", "views/now.js") for "<build>/views/now.js", else ("", rel).

    Only twelve lower-case hex characters count as a build segment, and only
    when a path follows; everything after it is checked as any app path is.
    """
    head, slash, tail = rel.partition("/")
    if slash and _APP_BUILD_SEGMENT.fullmatch(head):
        return head, tail
    return "", rel

# THE SHARED READS. These GETs are the expensive ones a cold page load asks
# for together (the nav badges and the view on screen) and every open page
# polls, so callers inside a few seconds of each other share one build
# (readcache.py). Keyed by path and query; only a 200 is kept, so an error is
# never served to anyone who did not cause it. The answer still carries its
# ETag and `no-cache`, because _send runs for every caller.
# THE ROUTE TABLE. One row per plain GET on either port that the map server
# keeps or guards. `ttl` and `stale` are readcache seconds: a 200 is kept for
# `ttl`, and for `stale` more it is still served at once while one build
# refreshes it (readcache.py). A row with ttl 0 is never kept. `writes_probe`
# marks a GET whose build writes (a probe row on the command queue, an expired
# stream): the read-only port never runs it, and serves a kept answer or 503.
# The v2 shared builds (apiv2/_context.py shared_build) keep the default window of
# SHARED_READS: SHARED_READ_SECONDS and no stale window.
class RouteMeta(NamedTuple):
    ttl: float
    stale: float
    writes_probe: bool = False


SHARED_READ_SECONDS = 5.0
# THE SLOW READS (#2319) take over a second to build cold, so each also keeps
# a stale window: inside SHARED_READ_SECONDS the cached answer is served at
# once; for the window after it the old answer is still served at once while
# one build refreshes it; past the window a caller waits for a build. Only a
# 200 is ever kept, and a refresh that fails keeps the good one. Every path
# here is a plain read keyed by path and query, with no per-caller data
# (tests/test_shared_reads.py lists them and the parameters they take). The
# council and health routes are still #2051's, not these. The decree console's
# poll joined them in #3624: its GET is a plain read, and a cold build pays the
# Jev card, so it shares a build and a stale window like the rest. Its POST (an
# order) stays out of the cache and drops the entry.
SLOW_READ_STALE_SECONDS = 30.0
# The aura and meter probes describe a fight in progress: a short window.
LIVE_PROBE_STALE_SECONDS = 10.0
ROUTE_META = {
    "/api/decree": RouteMeta(SHARED_READ_SECONDS, SLOW_READ_STALE_SECONDS),
    "/api/raidgoals": RouteMeta(SHARED_READ_SECONDS, SLOW_READ_STALE_SECONDS),
    "/api/levelroute": RouteMeta(SHARED_READ_SECONDS, SLOW_READ_STALE_SECONDS),
    "/api/needs": RouteMeta(SHARED_READ_SECONDS, SLOW_READ_STALE_SECONDS),
    "/api/wealth": RouteMeta(SHARED_READ_SECONDS, SLOW_READ_STALE_SECONDS),
    "/api/agenda": RouteMeta(SHARED_READ_SECONDS, SLOW_READ_STALE_SECONDS),
    "/api/guildgear": RouteMeta(SHARED_READ_SECONDS, SLOW_READ_STALE_SECONDS),
    "/api/guildprofessions": RouteMeta(SHARED_READ_SECONDS, SLOW_READ_STALE_SECONDS),
    "/api/guildrouting": RouteMeta(SHARED_READ_SECONDS, SLOW_READ_STALE_SECONDS),
    "/api/guildruns": RouteMeta(SHARED_READ_SECONDS, SLOW_READ_STALE_SECONDS),
    "/api/loot": RouteMeta(SHARED_READ_SECONDS, SLOW_READ_STALE_SECONDS),
    "/api/auras": RouteMeta(SHARED_READ_SECONDS, LIVE_PROBE_STALE_SECONDS, writes_probe=True),
    "/api/meter": RouteMeta(SHARED_READ_SECONDS, LIVE_PROBE_STALE_SECONDS, writes_probe=True),
    # /api/runtimeline reads one post-run report per recent run id (#1603), so
    # it is shared too rather than read once per open family page.
    "/api/map": RouteMeta(SHARED_READ_SECONDS, 0.0),
    "/api/wall": RouteMeta(SHARED_READ_SECONDS, 0.0),
    "/api/runtimeline": RouteMeta(SHARED_READ_SECONDS, 0.0),
    "/api/live": RouteMeta(SHARED_READ_SECONDS, 0.0),
    "/api/eye": RouteMeta(SHARED_READ_SECONDS, 0.0),
    # Expires stream rows on every read: never kept, never served on the
    # read-only port.
    "/api/watch": RouteMeta(0.0, 0.0, writes_probe=True),
}
# The rows a caller shares: every GET with a window.
SHARED_GET_PATHS = frozenset(p for p, meta in ROUTE_META.items() if meta.ttl > 0)
# The (ttl, stale) view of the rows that keep a stale window (the slow reads
# and the live probes); the shared-read tests read it.
SHARED_READ_WINDOWS = {p: (m.ttl, m.stale) for p, m in ROUTE_META.items() if m.stale > 0}
# Every builder on the shared cache opens its own realm reader (readcache.share),
# so a background refresh never reads through a request's closed session.
SHARED_READS = readcache.ReadCache(
    SHARED_READ_SECONDS,
    open_reader=lambda: realmread.Session(_connect),
    build_context=FAMILIES.request,
)


class _Captured:
    """Stands in for the handler while a shared read builds: keeps what it sends."""

    def __init__(self) -> None:
        self.sent: tuple | None = None

    def _send(self, code: int, ctype: str, body: bytes,
              cache_control: str = "no-store") -> None:
        self.sent = (code, ctype, body, cache_control)


class _NotShared(Exception):
    """A shared build that answered anything but a plain 200."""

    def __init__(self, sent: tuple | None) -> None:
        super().__init__("not a shareable answer")
        self.sent = sent


def _shared_key(path: str, query: dict) -> str:
    return path + "?" + "&".join(
        "%s=%s" % (k, v) for k in sorted(query) for v in query[k])


# What a /api/v2 handler is given: the request's realm reader (S2), the
# families (S3) and a bound presence reader (#718). The server module is kept
# as a narrow escape hatch for the world data that is none of those.
def _v2_context(read) -> _V2Context:
    return _V2Context(
        read=read,
        server=sys.modules[__name__],
        families=FAMILIES,
        presence=lambda names: v2_presence.of(read, names),
        shared=SHARED_READS,
    )


# THE ONE 503 AND SEND for a GET answered as handler(query, ctx) -> (status,
# payload): /api/v2 through apiv2.handle, and every v1 route moved to that shape
# (_get_route). One reader per request: it connects on the first read, so a
# request refused before any read opens nothing. A handler that raises is
# logged as `what` and answers 503, so a dead database reads as "world
# unreachable", never a blank page. `sender` is the request handler, or the
# stand-in a shared read builds against (_Captured). `dumps` goes to json.dumps:
# default=str for a payload that carries database values such as datetimes.
def _answer(sender, handler, query: dict, what: str, **dumps) -> None:
    try:
        with realmread.Session(_connect) as rd:
            code, payload = handler(query, _v2_context(rd))
        body = json.dumps(payload, **dumps).encode()
    except Exception:
        log.exception("%s", what)
        sender._send(503, "application/json", b'{"error": "world unreachable"}')
        return
    sender._send(code, "application/json", body)


def _craft_phase_rows(ctx, family) -> list:
    """The chosen family's craft phase, timestamps and log rows (#2369):
    `craft_rhythm.craft_window_page` over that family's one memo row, read
    through the request reader. Read-only - the site never advances the
    window - and a request with no reader, a family with no scheduled
    window, or a realm without the memo store all read as no windows rather
    than a failed family page."""
    reader = getattr(ctx, "read", None) if ctx is not None else None
    if reader is None or family not in craft_rhythm.CRAFT_WINDOW_SCHEDULE:
        return []
    try:
        rows = reader.rows(
            craft_rhythm.CRAFT_WINDOW_READ_SQL,
            (craft_rhythm.CRAFT_WINDOW_MEMO_KIND, family),
            what="overseer_bridge_memo",
        )
    except (pymysql.err.MySQLError, OSError):
        log.exception("craft phase: the memo rows could not be read")
        return []
    return craft_rhythm.craft_window_page(rows, time.time())


def _get_route(what: str, **dumps):
    """A v1 GET handler(query, ctx) -> (status, payload) as the method
    GET_ROUTES calls, answered by _answer; `what` is its failure's log line."""
    def wrap(handler):
        @functools.wraps(handler)
        def route(sender, query: dict) -> None:
            _answer(sender, handler, query, what, **dumps)
        return route
    return wrap


# Below this a gzip header and a trip through zlib cost more than they save.
# Only JSON is compressed: /api/frame answers a JPEG, which gzip cannot shrink.
GZIP_MIN_BYTES = 4096


# What is compressed. Static scripts and styles are compressed once at the best
# level and kept in _GZIP_KEPT; JSON bodies (including /shapes.json and shared
# API polls) are compressed at level 5 and kept in a separate bounded LRU so
# dynamic JSON never evicts static app assets.
_GZIP_JSON = "application/json"
_GZIP_STATIC = ("text/javascript", "text/css")
GZIP_KEPT_MAX = 128
GZIP_JSON_KEPT_MAX = 64
_GZIP_KEPT: "collections.OrderedDict" = collections.OrderedDict()
_GZIP_JSON_KEPT: "collections.OrderedDict" = collections.OrderedDict()
_GZIP_KEPT_LOCK = threading.Lock()


def _compressible(ctype: str) -> bool:
    kind = ctype.split(";")[0].strip()
    return kind == _GZIP_JSON or kind in _GZIP_STATIC


def _accepts_gzip(handler) -> bool:
    headers = getattr(handler, "headers", None)
    asked = headers.get("Accept-Encoding", "") if headers else ""
    for part in asked.split(","):
        name, _, params = part.strip().partition(";")
        if name.strip().lower() in ("gzip", "x-gzip"):
            weight = params.replace(" ", "").lower()
            if weight.startswith("q="):
                try:
                    refused = float(weight[2:] or 1) == 0
                except ValueError:
                    # A malformed weight is the caller's mistake, not a 500.
                    refused = False
                if refused:
                    return False
            return True
    return False


def _will_gzip(handler, ctype: str, body: bytes) -> bool:
    """Whether `_gzipped` would compress this response."""
    return (
        _compressible(ctype)
        and len(body) >= GZIP_MIN_BYTES
        and _accepts_gzip(handler)
    )


_SEMANTIC_VOLATILE_KEYS = frozenset((
    "uptime_seconds",
    "when_seconds",
    "generated_at",
    "freshest_seconds",
    "checked_at",
))
_SEMANTIC_HINTS = (
    b'"uptime_seconds"',
    b'"when_seconds"',
    b'"generated_at"',
    b'"freshest_seconds"',
    b'"checked_at"',
    b'"now"',
    b'"xp_per_hour"',
    b'"level_60_projection"',
)


def _is_json_number(val) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool)


def _is_series_point(pt) -> bool:
    return isinstance(pt, list) and len(pt) >= 2 and _is_json_number(pt[0])


def _is_series_payload(data: dict) -> bool:
    return (
        "basis" in data
        and isinstance(data.get("level"), list)
        and isinstance(data.get("xp_per_hour"), list)
        and ("guild" in data or "xp_per_hour_24h" in data)
    )


def _series_anchor_ts(level: list, xp_per_hour: list):
    for series in (level, xp_per_hour):
        if series and _is_series_point(series[-1]):
            return series[-1][0]
    return None


def _shift_series_points(
    points: list, anchor_ts, *, endpoints_only: bool = False
) -> list:
    if not points:
        return []
    if not endpoints_only:
        return [
            [pt[0] - anchor_ts, *pt[1:]] if _is_series_point(pt) else pt
            for pt in points
        ]
    shifted = [list(pt) if isinstance(pt, list) else pt for pt in points]
    for idx in {0, len(shifted) - 1}:
        pt = shifted[idx]
        if _is_series_point(pt):
            pt[0] = pt[0] - anchor_ts
    return shifted


def _normalize_series_projection(proj, anchor_ts) -> tuple[object, bool]:
    if not (isinstance(proj, dict) and _is_json_number(proj.get("at"))):
        return proj, False
    if anchor_ts is not None:
        return {**proj, "at": proj["at"] - anchor_ts}, True
    if proj.get("remaining_xp") == 0:
        return {**proj, "at": 0}, True
    return proj, False


def _normalize_series_payload(data: dict) -> tuple[dict, bool]:
    """Normalize rolling now-anchored timestamps in /api/v2/series payloads."""
    if not _is_series_payload(data):
        return data, False
    level = data["level"]
    xp_per_hour = data["xp_per_hour"]
    anchor_ts = _series_anchor_ts(level, xp_per_hour)
    out = dict(data)
    changed = False
    if anchor_ts is not None:
        if xp_per_hour:
            out["xp_per_hour"] = _shift_series_points(xp_per_hour, anchor_ts)
            changed = True
        if level:
            out["level"] = _shift_series_points(
                level, anchor_ts, endpoints_only="guild" not in data
            )
            changed = True
    proj, proj_changed = _normalize_series_projection(
        data.get("level_60_projection"), anchor_ts
    )
    if proj_changed:
        out["level_60_projection"] = proj
        changed = True
    return out, changed


def _strip_volatile_json(val, depth: int = 0) -> tuple[object, bool]:
    if isinstance(val, dict):
        changed = False
        out = {}
        for k, v in val.items():
            if k in _SEMANTIC_VOLATILE_KEYS:
                changed = True
                continue
            if depth == 0 and k == "now" and _is_json_number(v):
                changed = True
                continue
            cleaned, sub_changed = _strip_volatile_json(v, depth + 1)
            if sub_changed:
                changed = True
            out[k] = cleaned
        return out, changed
    if isinstance(val, list):
        changed = False
        out_list = []
        for item in val:
            cleaned, sub_changed = _strip_volatile_json(item, depth + 1)
            if sub_changed:
                changed = True
            out_list.append(cleaned)
        return out_list, changed
    return val, False


def _json_semantic_digest(body: bytes) -> tuple[bytes, bool]:
    """Return (sha256_digest, is_semantic) for a JSON body.

    Ignores volatile clock fields and normalizes rolling /api/v2/series
    timestamps so clock-only rebuilds share a weak ETag and gzip cache entry.
    Bodies with no volatile fields hash raw bytes directly in one pass.
    """
    if not any(hint in body for hint in _SEMANTIC_HINTS):
        return hashlib.sha256(body).digest(), False
    try:
        data = json.loads(body)
    except ValueError:
        return hashlib.sha256(body).digest(), False
    semantic = False
    if isinstance(data, dict):
        data, series_changed = _normalize_series_payload(data)
        if series_changed:
            semantic = True
    cleaned, stripped = _strip_volatile_json(data, 0)
    if stripped:
        semantic = True
    if not semantic:
        return hashlib.sha256(body).digest(), False
    canonical = json.dumps(cleaned, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(canonical).digest(), True


def _gzipped(
    handler,
    ctype: str,
    body: bytes,
    *,
    digest: bytes | None = None,
) -> bytes | None:
    """The body gzipped, or None when it should go out as it is."""
    if not _will_gzip(handler, ctype, body):
        return None
    kind = ctype.split(";")[0].strip()
    is_json = kind == _GZIP_JSON
    cache = _GZIP_JSON_KEPT if is_json else _GZIP_KEPT
    limit = GZIP_JSON_KEPT_MAX if is_json else GZIP_KEPT_MAX
    if is_json:
        body_digest = digest if digest is not None else _json_semantic_digest(body)[0]
        key = (kind, body_digest)
    else:
        body_digest = digest if digest is not None else hashlib.sha256(body).digest()
        key = (kind, len(body), body_digest)
    with _GZIP_KEPT_LOCK:
        kept = cache.get(key)
        if kept is not None:
            cache.move_to_end(key)
            return kept
    if not is_json:
        packed = gzip.compress(body, 9, mtime=0)
    else:
        packed = gzip.compress(body, 5, mtime=0)
    with _GZIP_KEPT_LOCK:
        cache[key] = packed
        while len(cache) > limit:
            cache.popitem(last=False)
    return packed


def _etag_from_digest(digest: bytes, *, weak: bool = False, gz: bool = False) -> str:
    """A strong or weak validator from a SHA-256 digest."""
    suffix = "-gz" if gz else ""
    prefix = "W/" if weak else ""
    return f'{prefix}"{digest.hex()[:24]}{suffix}"'


def _opaque_etag(tag: str) -> str:
    t = tag.strip()
    return t[2:] if t.startswith("W/") else t


def _etag_matches(asked: str, tag: str) -> bool:
    """RFC 9110 weak comparison for If-None-Match."""
    if not asked or not tag:
        return False
    target = _opaque_etag(tag)
    for part in asked.split(","):
        candidate = part.strip()
        if not candidate:
            continue
        if candidate == "*" or _opaque_etag(candidate) == target:
            return True
    return False


def _etag(body: bytes) -> str:
    """A strong validator for a response body: same bytes, same tag."""
    return _etag_from_digest(hashlib.sha256(body).digest())


def _fetch_decree() -> dict:
    """Everything the decree console reads, in one connection.

    Two questions, one trip: what the roster COLUMNS are set to, and what
    became of the orders this page has already sent.

    THE COMMAND ROWS ARE SCOPED TO THIS SURFACE, by `source`. Every order the
    web console sends is inserted with WEB_SOURCE (_insert_command, which is
    the same road the Discord path takes), so this reads back what THIS page
    caused and nothing else. A console that also showed the bridge's own
    traffic would report somebody else's orders as if the operator had given
    them, and the whole point of the view is that a line on it can be traced
    back to a thing that was pressed.

    Sits between `_ask_llm` and the Handler class deliberately: the Armory,
    Achievements, Questlog and Wealth endpoint suites each slice this file by
    their own fetch window, and a fetch dropped into one of them is read as
    part of a contract it has nothing to do with.
    """
    with realmread.Session(_connect) as rd:
        roster_rows = rd.rows(_ROSTER_FULL, (), fallback=_ROSTER_OLD,
                              what="overseer_roster")
        # THE OUTCOME ROWS ARE INDEX-BACKED. `idx_source_id (source, id)`,
        # shipped by the worldserver's own migrations and ensured in bridge.py
        # (_ensure_command_source_index), answers this as a backward scan of
        # this surface's own entries, newest first. With no key led by
        # `source`, ORDER BY id DESC walks the primary key back through the
        # whole table when this console's rows sit deep in it - the walk
        # _fetch_guild_routes ordered out of its own read.
        command_rows = rd.rows(
            "SELECT id, target_name, command, kind, status, detail, "
            "source, created_at FROM overseer_command WHERE source = %s "
            "ORDER BY id DESC LIMIT %s",
            (WEB_SOURCE, decree.OUTCOME_ROWS), what="overseer_command")
        # THE NEWEST JOB ROW PER CHARACTER, FROM ANY SOURCE. The goal loop
        # and the Discord bridge write job rows too, and this is what lets
        # decree.py tell "a later order replaced it" from "it never took".
        # Scope to the targets and ID tail present in command_rows so
        # idx_kind_target_id (kind, target_name, id) scans only active targets
        # in the recent tail; skip the read when command_rows has no job rows.
        job_rows = [
            r for r in command_rows
            if str(r.get("kind") or "") == decree.JOB_KIND and r.get("target_name")
        ]
        if job_rows:
            job_targets = sorted({str(r["target_name"]) for r in job_rows})
            min_job_id = min(int(r.get("id") or 0) for r in job_rows)
            holes = ", ".join(["%s"] * len(job_targets))
            newest_job_sql = (
                "SELECT target_name, MAX(id) AS id FROM overseer_command "
                "WHERE kind = 'job' AND target_name IN ({holes}) AND id >= %s "
                "GROUP BY kind, target_name"
            )
            newest_job_rows = rd.rows(
                newest_job_sql.format(holes=holes),  # noqa: S608 - placeholders only, values bound
                (*job_targets, min_job_id), what="overseer_command")
        else:
            newest_job_rows = []
        _with_family(rd, roster_rows)
        # The campaign queue (#209). The bridge's table, so a realm whose
        # bridge predates it reads as nothing queued.
        queue_rows = rd.rows(campaignqueue.SELECT_PENDING_SQL,
                             (), what=campaignqueue.TABLE)
        # The family's priority order (#1559). The bridge's table too, so a
        # realm whose bridge predates it reads as the default order.
        priority_rows = rd.rows(priorities.SELECT_SQL, (),
                                what=priorities.TABLE)
        db_now = rd.db_now()
    return {"roster_rows": roster_rows, "command_rows": command_rows,
            "newest_job_rows": newest_job_rows, "queue_rows": queue_rows,
            "priority_rows": priority_rows, "now": db_now}


def _with_family(rd, roster_rows: list) -> list:
    """Stamp each roster row with its overseer_roster.family, in place.

    A SEPARATE READ, not a column added to _ROSTER_FULL: that statement is
    shared with the current-goal banner, and a realm whose roster predates
    the family column would drop the whole full read to _ROSTER_OLD and lose
    the job and campaign columns with it. Here a missing column costs only
    the family split, and every row reads as one family, which is what the
    console did before there were two.
    """
    family_rows = rd.rows("SELECT name, family FROM overseer_roster",
                          what="overseer_roster family")
    by_name = {r["name"]: r.get("family") or "" for r in family_rows}
    for row in roster_rows:
        row["family"] = by_name.get(row.get("name"), "")
    return roster_rows


def _with_levels(rd, roster_rows: list) -> list:
    """Stamp each roster row with its saved level, race and map_id, in place.

    Read for the queue card (#209), whose every entry is checked against the
    family's weakest level, its faction and its continent. A realm that
    cannot answer leaves the rows unstamped, and the queue card then refuses
    with "nobody's level can be read" rather than guessing.
    """
    names = sorted({str(r.get("name")) for r in roster_rows if r.get("name")})
    if not names:
        return roster_rows
    found = {r["name"]: r for r in rd.rows(
        campaignqueue.level_rows_sql(len(names)), tuple(names),
        what="characters for levels")}
    for row in roster_rows:
        got = found.get(row.get("name"))
        if got is not None:
            row.update(level=got.get("level"), race=got.get("race"),
                       map_id=got.get("map_id"))
    return roster_rows


def _apply_queue(cur, plan) -> int:
    """Replace one family's pending queue with `plan`'s entries (#209).

    The same two statements the bridge's Discord path runs, named once in
    campaignqueue. A realm with no queue table yet changes nothing, and says
    so, rather than 503ing the console.
    """
    try:
        cur.execute(campaignqueue.CANCEL_SQL, (plan.family,))
        changed = cur.rowcount or 0
        for position, entry in enumerate(plan.entries):
            cur.execute(*campaignqueue.insert_order(
                plan.family, position, entry, plan.source or WEB_SOURCE))
            changed += 1
    except pymysql.err.MySQLError as exc:
        if not (exc.args and exc.args[0] in _DEGRADED):
            raise
        log.warning("decree: %s is not writable on this realm (%s) - the "
                    "bridge creates it when it starts", campaignqueue.TABLE,
                    exc.args[0])
        return 0
    if plan.entries:
        _end_trade_turn(cur, plan.family)
    return changed


def _end_trade_turn(cur, family: str) -> None:
    """End the family's live trade turn, so the order starts on the next
    queue pass (campaignqueue.TURN_END_SQL, #3805). A realm with no turn
    table yet has no turn to end."""
    try:
        cur.execute(campaignqueue.TURN_END_SQL, (family,))
    except pymysql.err.MySQLError as exc:
        if not (exc.args and exc.args[0] in _DEGRADED):
            raise


def _apply_priorities(cur, order: tuple) -> int:
    """Store the family's priority order, one row (#1559).

    The statement is priorities.UPSERT_SQL and the value is the order
    decree.plan_order already validated; nothing is decided here. 1 when the
    row changed, 0 when it already held this order (no CLIENT_FOUND_ROWS) or
    when this realm has no table yet - the bridge creates it when it starts,
    exactly as it does the campaign queue's.
    """
    try:
        cur.execute(priorities.UPSERT_SQL,
                    (priorities.stored_value(order), WEB_SOURCE))
    except pymysql.err.MySQLError as exc:
        if not (exc.args and exc.args[0] in _DEGRADED):
            raise
        log.warning("decree: %s is not writable on this realm (%s) - the "
                    "bridge creates it when it starts", priorities.TABLE,
                    exc.args[0])
        return 0
    changed = 1 if (cur.rowcount or 0) > 0 else 0
    log.info("decree: priorities %s (changed=%d): %s",
             priorities.trace(order), changed, priorities.prompt_line(order))
    return changed



# --- the console's write path (tracker-b8102c35) -----------------------------------
#
# ONE STATEMENT PER COLUMN, LOOKED UP BY NAME. decree.plan_order decides which
# column and what value; these two tables are the only place a column name
# reaches SQL, and they are fixed dicts keyed by that module's own constants -
# the same shape as GET_ROUTES, and for the same reason. An Update naming a
# column that is not in here is a miss, not a statement assembled out of a
# string. Values are still bound, always.
_ROSTER_SET = {
    decree.CAMPAIGN_WANTED:
        "UPDATE overseer_roster SET dungeon_runs_wanted = %s WHERE name = %s",
    decree.CAMPAIGN_DONE:
        "UPDATE overseer_roster SET dungeon_runs_done = %s WHERE name = %s",
    decree.TRAVEL_COLUMN:
        "UPDATE overseer_roster SET travel_npc = %s WHERE name = %s",
}
# THE GUARDED FORM, and it is bridge._write_trade_errand's own WHERE clause
# rather than a new one: an aim given from this page must not erase an errand
# the profession planner wrote. decree.Update.if_free is what picks it.
_ROSTER_SET_IF_FREE = {
    decree.TRAVEL_COLUMN:
        "UPDATE overseer_roster SET travel_npc = %s WHERE name = %s "
        "AND (travel_npc = '' OR travel_npc = %s)",
}

# ONE ORDER AT A TIME FROM THIS PROCESS. ThreadingHTTPServer runs a thread per
# request, and a job order is one INSERT per character: two taps a second
# apart would otherwise interleave their fan-outs and leave half the family on
# one mode and half on another - the split agenda.job_split exists to REPORT,
# and nothing this page does should be the thing that causes it. The lock is
# held across the plan as well as the writes, so an order is planned against
# the roster it is about to be applied to.
_DECREE_LOCK = threading.Lock()
# The restart-notice entry counts and inserts under one lock, so two
# calls at once cannot both pass the rate limit (#2366).
_RESTART_NOTICE_LOCK = threading.Lock()

# 1146 missing table, 1054 missing column, 1265 an ENUM value this realm's
# schema has never heard of. The same three a degraded schema produces on the
# read side, plus the one bridge._insert_share already guards kind= inserts
# with: 'job' arrives with mod-overseer's SQL and this process deploys
# separately, so a worldserver that predates it rejects the row under strict
# mode rather than storing something else.
_DEGRADED = (1054, 1146, 1265)


def _fetch_guildrun_facts(guild=None) -> dict:
    """What the planner needs to seat one guild run, read fresh for this order.

    The statements are the bridge's own (guildfacts.MEMBERS_SQL and the
    guildrun constants); nothing is judged here. A name that is not one of
    the planner's guilds reads no members, and decree.plan_order refuses it
    in its own words.
    """
    guilds = guildrun.limits().guilds
    named = guildrun.resolve_guild(guild, guilds)
    facts = {"guilds": guilds, "guild": named, "rows": [], "family": set(),
             "busy": set(), "resting": set(), "benched": frozenset(),
             "active": {}, "history": [], "finder_floors": {}, "boss_levels": {}}
    if not named:
        return facts
    bounds = guildrun.limits()
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(guildfacts.MEMBERS_SQL.format(holes="%s"), [named])
            facts["rows"] = list(cur.fetchall())
            cur.execute("SELECT name FROM overseer_roster")
            facts["family"] = {r["name"] for r in cur.fetchall()}
            ran = guildrun.order_facts(cur, bounds.cooldown_minutes)
            facts.update(ran)
            try:
                cur.execute("SELECT in_name FROM overseer_family_standin")
                facts["busy"] = facts["busy"] | {str(r["in_name"]) for r in cur.fetchall() if r.get("in_name")}
            except pymysql.err.MySQLError as exc:
                if not (exc.args and exc.args[0] == 1146):
                    raise
            cur.execute("SELECT map_id, min_level FROM acore_world.dungeon_access_template "
                        "WHERE difficulty = 0")
            facts["finder_floors"] = {r["map_id"]: r["min_level"] for r in cur.fetchall()}
            cur.execute(guildrun.BOSS_LEVELS_SQL)
            facts["boss_levels"] = {r["map_id"]: r["level"] for r in cur.fetchall()
                                    if r.get("map_id") is not None and r.get("level") is not None}
    finally:
        conn.close()
    return facts


def _apply_guild_run(cur, decision) -> int:
    """Write one planned guild run: the planner's own row and finder command.
    1 when written, 0 when this realm has no guild run table yet."""
    try:
        run_id = guildrun.start_run(cur, decision)
    except pymysql.err.MySQLError as exc:
        if not (exc.args and exc.args[0] in _DEGRADED):
            raise
        log.warning("decree: overseer_guild_run is not writable on this realm "
                    "(%s) - the bridge creates it when it starts", exc.args[0])
        return 0
    if run_id is None:
        log.info("decree: %s began a run before this order was written; "
                 "nothing formed", decision.plan.pool.guild)
        return 0
    log.info("decree: guild run %d for %s into %s: %s", run_id,
             decision.plan.pool.guild, decision.door.keyword,
             ", ".join(decision.chosen.names))
    return 1


def _apply_talk_order(cur, talk) -> int:
    """Persist one ordered run record in overseer_ordered_run (#4623)."""
    try:
        cur.execute(talkorder.CREATE_SQL)
        cur.execute(
            talkorder.INSERT_SQL,
            (
                talk.family,
                talk.keyword,
                talk.dungeon,
                json.dumps(list(talk.party)),
                json.dumps(list(talk.extra_members)),
                talk.text,
                talk.source,
            ),
        )
    except pymysql.err.MySQLError as exc:
        if not (exc.args and exc.args[0] in _DEGRADED):
            raise
        log.warning(
            "decree: %s is not writable on this realm (%s)",
            talkorder.TABLE,
            exc.args[0],
        )
        talk.unrecorded.append(exc.args[0])
        return 0
    return cur.rowcount or 1


def _fetch_roster_rows() -> list:
    """The roster an order is planned against.

    THE SAME TWO STATEMENTS as the console's own read, so a plan and the page
    agree about who is enabled - and every planner needs only `name`, `enabled`
    and `lead`, which is exactly what the fallback carries.

    A realm whose overseer_roster predates the campaign columns (a missing
    column, 1054) is the one most likely to need the thinner read, so this
    goes through the realm reader's guarded read like the console's own.
    """
    with realmread.Session(_connect) as rd:
        rows = rd.rows(_ROSTER_FULL, fallback=_ROSTER_OLD, what="overseer_roster")
        # Each member's level, race and map, which the queue card checks
        # (#209); then the same family stamp the console's read gets, so an
        # order is planned against the families the page drew.
        rows = _with_levels(rd, rows)
        return _with_family(rd, rows)


def _fetch_guild_members(guild=None) -> tuple[list, dict]:
    """Fresh commandable members of the named guild, and every guild's name.

    BOUNDED: only the named guild's live bots are read, and no more than one
    past the muster cap, since decree.plan_order only needs to know the guild
    is over the cap, not by how much. A name that matches no guild reads no
    membership, and plan_order refuses it in its own words.
    """
    with realmread.Session(_connect) as rd:
        guilds = rd.must("SELECT guildid, name FROM guild")
        names = {int(row["guildid"]): row["name"] for row in guilds}
        wanted = guild.strip().lower() if isinstance(guild, str) else ""
        guild_id = next(
            (gid for gid, name in sorted(names.items()) if name.lower() == wanted),
            None,
        )
        if guild_id is None:
            return [], names
        members = rd.must(
            "SELECT c.name, s.level, s.is_bot, gm.guildid AS guild_id "
            "FROM guild_member gm JOIN characters c ON c.guid = gm.guid "
            "JOIN overseer_snapshot s ON s.name = c.name "
            "WHERE gm.guildid = %s AND s.is_bot "
            "AND s.updated_at > NOW() - INTERVAL 60 SECOND "
            "ORDER BY s.level DESC, c.name LIMIT %s",
            (guild_id, decree.fanout.MAX_FANOUT_TARGETS + 1),
        )
    return members, names


def _fetch_talk_facts(text, roster_rows: list) -> dict:
    """Live realm pre-flight facts for a run ordered in one sentence (#4623)."""
    families: dict[str, tuple[str, ...]] = {}
    for key in decree.family_keys(roster_rows):
        names = tuple(
            str(r["name"])
            for r in decree._rows_of(roster_rows, key)
            if int(r.get("enabled") or 0) and r.get("name")
        )
        if names:
            families[key] = names
    parsed = talkorder.parse(text if isinstance(text, str) else "", families)
    if not parsed.ok:
        return {"characters": {}, "presence": {}, "active_runs": {}}

    party_names = list(dict.fromkeys(parsed.party))
    characters: dict[str, dict] = {}
    presence: dict[str, dict] = {}
    active_runs: dict[str, dict] = {}
    with realmread.Session(_connect) as rd:
        if party_names:
            holes = ", ".join(["%s"] * len(party_names))
            rows = rd.rows(
                "SELECT name, level, class AS class_id, race, map AS map_id "  # noqa: S608
                f"FROM characters WHERE name IN ({holes})",
                tuple(party_names),
                what="characters",
            )
            for row in rows:
                characters[str(row["name"])] = dict(row)
            canonical = list(characters)
            if canonical:
                from apiv2 import presence as v2presence

                presence = v2presence.of(rd, canonical)
        fam_members = list(parsed.family_members)
        if fam_members:
            fholes = ", ".join(["%s"] * len(fam_members))
            run_rows = rd.rows(
                "SELECT id, leader_name, map_id, state "  # noqa: S608
                f"FROM overseer_dungeon_run WHERE ended_at IS NULL "
                f"AND leader_name IN ({fholes}) ORDER BY id DESC LIMIT 1",
                tuple(fam_members),
                what="overseer_dungeon_run",
            )
            if run_rows:
                rr = run_rows[0]
                active_runs[parsed.family] = {
                    "id": rr.get("id"),
                    "dungeon": achievements.dungeon_name(int(rr.get("map_id") or 0))
                    or f"map {rr.get('map_id')}",
                    "state": str(rr.get("state") or "inside"),
                }
    return {
        "characters": characters,
        "presence": presence,
        "active_runs": active_runs,
    }


def _apply_order(order) -> int:
    """Run one planned order and report how many writes CHANGED a row.

    Decides nothing. `order` already carries the exact rows and columns, and
    every guard below is about a degraded schema rather than about whether the
    order was a good idea - decree.plan_order made that call.

    CHANGED, NOT MATCHED. pymysql does not set CLIENT_FOUND_ROWS, so an UPDATE
    writing the value a row already holds reports 0. decree.order_result owns
    the sentence that says so.

    A DEGRADED WRITE IS LOGGED AND SKIPPED, never swallowed silently and never
    allowed to cost the rest of the family - the same rule bridge._set_job
    keeps on the identical fan-out. The count comes back short, and the count
    is what the operator is shown.
    """
    changed = 0
    conn = _connect()
    try:
        with conn.cursor() as cur:
            for row in order.rows:
                try:
                    cur.execute(
                        "INSERT INTO overseer_command "
                        "(target_name, command, kind, source) "
                        "VALUES (%s, %s, %s, %s)",
                        (row.target_name, row.command, row.kind, WEB_SOURCE),
                    )
                except pymysql.err.MySQLError as exc:
                    if not (exc.args and exc.args[0] in _DEGRADED):
                        raise
                    log.warning(
                        "decree: overseer_command will not take kind=%r for %s "
                        "(%s) - this realm needs the worldserver image "
                        "carrying mod-overseer's SQL",
                        row.kind, row.target_name, exc.args[0],
                    )
                    continue
                changed += 1
            for up in order.updates:
                table = _ROSTER_SET_IF_FREE if up.if_free else _ROSTER_SET
                sql = table.get(up.column)
                if sql is None:
                    # Unreachable while decree.py and these tables agree, and
                    # said out loud rather than passed over: the one way to
                    # get here is a new column planned with no statement
                    # behind it, which would otherwise look like a write that
                    # simply did nothing.
                    log.error("decree: no statement for column %r", up.column)
                    continue
                params = ((up.value, up.name, up.value) if up.if_free
                          else (up.value, up.name))
                try:
                    cur.execute(sql, params)
                except pymysql.err.MySQLError as exc:
                    if not (exc.args and exc.args[0] in _DEGRADED):
                        raise
                    log.warning(
                        "decree: overseer_roster.%s is not writable on this "
                        "realm (%s) - %s keeps whatever it had",
                        up.column, exc.args[0], up.name,
                    )
                    continue
                changed += cur.rowcount
            if order.queue is not None:
                changed += _apply_queue(cur, order.queue)
            if order.priorities is not None:
                changed += _apply_priorities(cur, order.priorities)
            if order.guild_run is not None:
                changed += _apply_guild_run(cur, order.guild_run)
            if getattr(order, "talk", None) is not None:
                changed += _apply_talk_order(cur, order.talk)
    finally:
        conn.close()
    return changed


# --- the virtual game client over the Watch streams -----------------------
# One character at a time, and only a character on a family roster: the name
# from the request is compared against FAMILIES.families() before any of
# these run, so every query below is bound to a name the database already
# listed as family. Read only, like every other GET here.
_CLIENT_INVENTORY = (
    "SELECT ci.bag, ci.slot, ci.item AS item_guid, ii.itemEntry AS entry, "
    "ii.count, it.name AS item_name, it.Quality AS quality, it.displayid, "
    "it.ContainerSlots AS container_slots, "
    # What the page groups the stacks by (vclient.item_category).
    "it.class AS item_class, it.subclass AS item_subclass "
    "FROM characters c "
    "JOIN character_inventory ci ON ci.guid = c.guid "
    "JOIN item_instance ii ON ii.guid = ci.item "
    "LEFT JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE c.name = %s"
)
_CLIENT_MONEY = "SELECT money FROM characters WHERE name = %s"
_CLIENT_GUILD = (
    "SELECT g.guildid AS guild_id, g.name AS guild_name, "
    "g.BankMoney AS bank_money "
    "FROM characters c JOIN guild_member gm ON gm.guid = c.guid "
    "JOIN guild g ON g.guildid = gm.guildid WHERE c.name = %s"
)
_CLIENT_GUILD_TABS = (
    "SELECT TabId AS tab_id, TabName AS tab_name, TabIcon AS tab_icon "
    "FROM guild_bank_tab WHERE guildid = %s ORDER BY TabId"
)
_CLIENT_GUILD_ITEMS = (
    "SELECT gbi.TabId AS tab_id, gbi.SlotId AS slot_id, "
    "ii.itemEntry AS entry, ii.count, it.name AS item_name, "
    "it.Quality AS quality, it.displayid, "
    # What bankpolicy.why_stored reads (#320).
    "it.class AS item_class, it.fire_res AS fire_res, "
    # The grid's category headers (vclient.item_category).
    "it.subclass AS item_subclass "
    "FROM guild_bank_item gbi "
    "JOIN item_instance ii ON ii.guid = gbi.item_guid "
    "LEFT JOIN acore_world.item_template it ON it.entry = ii.itemEntry "
    "WHERE gbi.guildid = %s"
)
# Tooltips by item entry. A template does not change while the world is up.
# The item book widened to what a bag holds: the Armory's covers only what can
# be equipped, and a bag is mostly cloth, food and quest items.
CLIENT_BOOK = vclient.load_book(HERE, ITEMS)
CLIENT_ICONS = CLIENT_BOOK.icons


def _client_guild(cur, name: str) -> dict | None:
    cur.execute(_CLIENT_GUILD, (name,))
    return cur.fetchone()


def _fetch_client_inventory(name: str) -> dict:
    """Every inventory row one character has, and their purse."""
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(_CLIENT_INVENTORY, (name,))
            rows = list(cur.fetchall())
            cur.execute(_CLIENT_MONEY, (name,))
            money = cur.fetchone()
    finally:
        conn.close()
    return {"rows": rows, "money": money["money"] if money else None}


def _fetch_client_guild_bank(name: str) -> dict:
    """The character's guild, its bought tabs and what is in them, each item
    with the sentence that says why it is there (#320)."""
    conn = _connect()
    try:
        with conn.cursor() as cur:
            guild = _client_guild(cur, name)
            tabs: list = []
            items: list = []
            if guild is not None:
                cur.execute(_CLIENT_GUILD_TABS, (guild["guild_id"],))
                tabs = [dict(r) for r in cur.fetchall()]
                cur.execute(_CLIENT_GUILD_ITEMS, (guild["guild_id"],))
                items = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()
    for tab in tabs:
        kept = guildbank.TAB_BY_ID.get(int(tab.get("tab_id", -1)))
        if kept is not None:
            tab["tab_holds"] = kept.holds
    for item in items:
        item["why"] = bankpolicy.why_stored(item)
    return {"guild": guild, "tab_rows": tabs, "item_rows": items}


def _fetch_bank_policy(names) -> dict:
    """item guid -> bankpolicy.Placement for one family, or none.

    The same three reads and the same judgement the bridge's bank passes act
    on (bankpolicy.read), so the page says what the passes do. A failed read
    is no lines, not a broken page.
    """
    names = [str(n) for n in names or () if n]
    if not names:
        return {}
    try:
        conn = _connect()
        try:
            with conn.cursor() as cur:
                return bankpolicy.place(bankpolicy.read(cur, names))
        finally:
            conn.close()
    except Exception:
        log.exception("bank policy unreadable; the page shows no bank reasons")
        return {}


def _with_bank_reasons(rows, placed: dict) -> list:
    """Inventory rows with each placed stack's line as `why` (#320)."""
    out = []
    for row in rows:
        row = dict(row)
        placement = placed.get(int(row.get("item_guid") or 0))
        if placement is not None:
            row["why"] = placement.line
        out.append(row)
    return out


def _family_scope(query: dict):
    """(names, family key, every family) for a request's `family` key.

    The one place the per-family panels read the request, so the rule
    /api/family was written with holds for all of them: the key selects
    among families the DATABASE reports and nothing else from the request
    reaches a reader.
    """
    which = query.get("family", [""])[0]
    rosters = FAMILIES.families()
    chosen = which if which in rosters else FAMILIES.default()
    return rosters.get(chosen, []), chosen, list(rosters)


# The only Content-Length the handler accepts: plain ASCII digits.
_CONTENT_LENGTH_RE = re.compile(r"[0-9]+")


class _CountingReader:
    """The request socket's reader, counting every byte it hands out.

    The handler compares the count against Content-Length to learn whether a
    request body was read in full before the response goes out. Anything not
    defined here passes straight through to the wrapped reader.
    """

    def __init__(self, raw) -> None:
        self._raw = raw
        self.count = 0

    def _counted(self, data: bytes) -> bytes:
        self.count += len(data)
        return data

    def read(self, *args) -> bytes:
        return self._counted(self._raw.read(*args))

    def read1(self, *args) -> bytes:
        return self._counted(self._raw.read1(*args))

    def readline(self, *args) -> bytes:
        return self._counted(self._raw.readline(*args))

    def readinto(self, buf) -> int | None:
        n = self._raw.readinto(buf)
        self.count += n or 0
        return n

    def __getattr__(self, name):
        return getattr(self._raw, name)


class Handler(BaseHTTPRequestHandler):
    # Persistent connections avoid paying a fresh TCP handshake on every poll
    # and asset request. Every response either sends Content-Length or has no
    # body (304), and `timeout` bounds idle sockets. A response sent before
    # the request body was read in full closes the connection (end_headers):
    # the unread bytes would otherwise be parsed as the next request, which
    # is request smuggling behind the ingress.
    protocol_version = "HTTP/1.1"
    # Socket reads and writes give up after this long. Without it a client
    # that opens a connection and sends nothing, or declares a body it never
    # sends, holds one thread of the threading server for as long as it
    # likes, and there is no cap on threads.
    timeout = 30

    def do_GET(self):  # noqa: N802 (stdlib naming)
        # A lookup and nothing else. Every GET endpoint takes the parsed
        # query and owns its own method, so adding one is a row in the table
        # at the foot of this class - not another branch here. The chain this
        # replaced had reached eight and tripped the complexity cap when
        # /api/watch landed (tracker-875b3bee).
        path = self.path.split("?", 1)[0]
        handler = self.GET_ROUTES.get(path)
        if handler is None:
            # The one prefix route: a model-viewer file is named by its
            # path, so the table cannot hold every one.
            if path.startswith(MODEL_PREFIX):
                self._modelviewer(path[len(MODEL_PREFIX):])
                return
            # The app's own modules and styles, and the v2 reads: one file
            # or one endpoint per name, so neither fits a fixed table.
            if path.startswith(APP_PREFIX):
                self._app_file(path[len(APP_PREFIX):])
                return
            if path.startswith(CLIPS_PREFIX):
                self._clip_file(unquote(path[len(CLIPS_PREFIX):]))
                return
            if path.startswith((apiv2.PREFIX, apiv3.PREFIX)):
                with FAMILIES.request():
                    # Keep explicit empty v3 filters so validation can
                    # refuse them before a scoped request widens.
                    self._v2(path, parse_qs(urlsplit(self.path).query,
                                            keep_blank_values=path in (
                                                "/api/v3/chat",
                                                "/api/v3/council",
                                                "/api/v3/feed")))
                return
            self._send(404, "text/plain", b"not found")
            return
        query = parse_qs(urlsplit(self.path).query)
        with FAMILIES.request():
            if path in SHARED_GET_PATHS:
                self._shared_get(handler, path, query)
                return
            handler(self, query)

    def _shared_get(self, handler, path: str, query: dict) -> None:
        """Answer from a build shared with callers of the last few seconds.

        The handler runs against a stand-in that keeps what it would send. A
        200 is shared; anything else is sent as it is and kept for nobody.
        """
        def build():
            stand_in = _Captured()
            handler(stand_in, query)
            if stand_in.sent is None or stand_in.sent[0] != 200 or stand_in.sent[3] != "no-store":
                raise _NotShared(stand_in.sent)
            return stand_in.sent

        try:
            meta = ROUTE_META[path]
            self._send(*SHARED_READS.get(
                _shared_key(path, query), build, ttl=meta.ttl, stale=meta.stale))
        except _NotShared as refused:
            self._send(*(refused.sent or (500, "text/plain", b"no answer")))

    def _modelviewer(self, path: str) -> None:
        """GET /modelviewer/<path> - Wowhead's model data, through the cache.

        The page cannot fetch this from wow.zamimg.com itself (see
        modelviewer.py), so it is fetched here once and kept. A refused
        path is a 404 that never leaves the pod; an unreachable upstream
        is a 502, which the page's own timeout turns into the paper doll.
        """
        r = MODELS.serve(path)
        if r.status == 502:
            log.warning("model viewer: upstream failed for %s", path)
        elif r.status == 404:
            # THE FAILURE THAT HIDES (tracker-be9bde81), and the reason this line
            # exists at all. The viewer asks for one metadata file per worn
            # piece and, when it does not get one, drops that piece and draws
            # the rest without raising anything: a character whose legs and
            # boots were dropped is drawn in its underwear and bare feet,
            # which is exactly how a character wearing neither is drawn. Left
            # unlogged, the only witness is somebody looking at the picture.
            # The body is the store's own reason, and the two reasons are
            # different problems: a path THIS server would not serve is a bug
            # here, a file the model host has not got is not.
            log.warning("model viewer: %s for %s", r.body.decode(), path)
        self._send(r.status, r.content_type, r.body, r.cache_control)

    def _index(self, _query: dict) -> None:
        # THE ONE FILE HERE THAT IS NOT SERVED VERBATIM. Every other
        # static file is the same bytes on every realm; the page is not,
        # because it has to know which path it was reached under before it
        # can build a single URL. basepath.py says what goes wrong when it
        # does not, and it is not a broken link.
        # The build is stamped in beside the mount (appbuild.py), so an open
        # tab can tell when the server holds newer app code than it runs.
        # The modulepreload links go in first (appbuild.preload), carrying the
        # same placeholders as the rest of the page, so the mount and the
        # build are stamped into them with everything else.
        self._send_file("index.html", "text/html; charset=utf-8",
                        transform=lambda body: appbuild.stamp(
                            basepath.apply(appbuild.preload(body, HERE), BASE_PATH),
                            appbuild.fingerprint(HERE)))

    def _app_file(self, rel: str) -> None:
        """GET /app/[<build>/]<path> - one served file of the operations app.

        Only plain lower-case paths ending in .js, .css or .woff2, inside app/, are
        served: no dot segments, no other kinds of file, nothing outside the
        directory. Anything else is a 404, never a read.

        The page names its files as /app/<build>/<path> (appbuild.py), so a
        browser can keep a file of the current build for good: the bytes under
        that name never change. A build segment that is not the current one
        (a tab from before a deploy) gets the current bytes with `no-store`
        and no ETag, so no cache keeps them under the old name. The path without a build segment answers as
        it always has.
        """
        build, rel = _split_app_build(rel)
        kind = _app_file_kind(rel)
        full = os.path.realpath(os.path.join(HERE, "app", rel)) if kind else ""
        if not kind or not full.startswith(_APP_DIR + os.sep) or not os.path.isfile(full):
            self._send(404, "text/plain", b"not found")
            return
        # Open the path that was checked, not one rebuilt from `rel`.
        if build and build == appbuild.fingerprint(HERE):
            self._send_file("app file", _APP_TYPES[kind], path=full,
                            cache_control=APP_IMMUTABLE)
            return
        if build:
            # A stale build (#2310): the current bytes, kept by nobody. No
            # ETag either, so an old tab can never turn this into a 304 for
            # bytes it holds from another build.
            self._send_file("app file", _APP_TYPES[kind], path=full,
                            revalidate=False)
            return
        self._send_file("app file", _APP_TYPES[kind], path=full)

    def _clip_file(self, name: str) -> None:
        """GET /clips/<file> - a saved clip, streamed, with Range support.

        Only a file name the ledger holds in a ready row is served, and the
        file opened is the one the ROW names, never the request's text. No
        directory, or no such row or file, is a 404 and no error.
        """
        found = _ready_clip_path(name)
        if found is _LEDGER_DOWN:
            self._send(503, "application/json", b'{"error": "world unreachable"}')
            return
        try:
            f = open(found, "rb") if found else None
        except OSError:
            f = None
        if f is None:
            self._send(404, "text/plain", b"not found")
            return
        with f:
            size = os.fstat(f.fileno()).st_size
            span = clipserve.parse_range(self.headers.get("Range"), size)
            if span == clipserve.UNSATISFIABLE:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206 if span else 200)
            clipserve.headers(size, span, send=self.send_header,
                              content_type=(clipserve.POSTER_TYPE
                                            if found.endswith(".jpg")
                                            else clipserve.CONTENT_TYPE))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            first, last = span if span else (0, size - 1)
            try:
                clipserve.stream(f, self.wfile, first, last)
            except (BrokenPipeError, ConnectionResetError):
                pass  # the player seeked away or closed; nothing to report

    def _v2(self, path: str, query: dict) -> None:
        """GET /api/v2/... and /api/v3/... - the reads the operations app
        adds (apiv2/, apiv3/), one package per prefix and one answer shape."""
        package = apiv3 if path.startswith(apiv3.PREFIX) else apiv2
        _answer(self, lambda q, ctx: package.handle(path, q, ctx), query,
                ("v3" if package is apiv3 else "v2") + " read failed: " + path)

    def _jquery_file(self, _query: dict) -> None:
        # Wowhead's model viewer needs jQuery. Vendored (3.7.1, verified
        # against the hash code.jquery.com publishes) and served from here
        # so the page reaches no third host for it.
        self._send_file("jquery.min.js", "text/javascript; charset=utf-8")

    # THE HOME SCREEN FILES (the page's <link rel="manifest"> and its
    # apple-touch-icon). Same bytes on every realm, like the files above: the
    # manifest's URLs are relative, so each realm's copy resolves against the
    # path it was fetched under and opens that realm, not the root.
    def _sw_file(self, _query: dict) -> None:
        """Serve the mount-scoped service worker and its precache list."""

        # Served at the mount with the mount's scope so every precached URL and
        # the worker's own registration stay inside this realm's prefix (#2314).
        def _render(body: bytes) -> bytes:
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                index_html = appbuild.preload(f.read(), HERE)
            return appbuild.stamp_worker(
                basepath.apply(body, BASE_PATH), appbuild.fingerprint(HERE), index_html
            )

        self._send_file(
            "app/sw.js",
            "text/javascript; charset=utf-8",
            transform=_render,
            extra_headers=(("Service-Worker-Allowed", (BASE_PATH or "") + "/"),),
        )

    def _manifest_file(self, _query: dict) -> None:
        self._send_file("manifest.webmanifest", "application/manifest+json")

    def _touch_icon(self, _query: dict) -> None:
        self._send_file("apple-touch-icon.png", "image/png")

    def _icon_192(self, _query: dict) -> None:
        self._send_file("icon-192.png", "image/png")

    def _icon_512(self, _query: dict) -> None:
        self._send_file("icon-512.png", "image/png")

    def _shapes_file(self, _query: dict) -> None:
        # The zone REGIONS, built from zones.json by tools/gen_shapes.py.
        # Served rather than inlined so the page and the dots keep reading
        # the same committed geometry.
        self._send_file("shapes.json", "application/json",
                        cache_control="public, max-age=86400")

    @_get_route("realm query failed")
    def _realm(_query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/realm - which world this page is showing, and its build.

        FIRST AMONG THE HANDLERS, above even the map, and outside every window
        the tab suites slice this class by. Every other endpoint answers a
        question about a world; this one answers which world, and that is the
        question the rest of the answers are only meaningful inside of.

        No parameters. This describes the deployment, not anybody the caller
        can name, so there is no user input to validate and none is read.

        A FAILED POLL LEAVES THE LAST BANNER STANDING, like every other poll on
        this page - but the reason is sharper here. The realm has not changed
        because a query timed out, so replacing a correct label with an empty
        one would be the page losing information it already had. The case that
        actually matters is the FIRST poll failing, and that is handled in the
        page rather than here: index.html ships the not-verified state as its
        static markup, so a page that never hears from this endpoint at all
        shows the alarm rather than nothing.

        A read that fails answers 503 (_answer), and the page keeps its banner.
        """
        payload = realm.build_realm(**_fetch_realm())
        # The page this server would serve now; an open tab compares it
        # with the one it was served as (basepath.PAGE_PLACEHOLDER).
        payload["page"] = _page_version()
        payload["app_page"] = _page_version("index.html")
        # The page and every app script and stylesheet (appbuild.py):
        # a deploy that changes only app/ moves this and not `page`.
        payload["app_build"] = appbuild.fingerprint(HERE)
        # Which commit runs, and how long the bridge has (deployinfo.py).
        payload["deploy"] = deployinfo.info(_bridge_started())
        payload.update(_realm_families())
        return 200, payload

    def _healthz(self, _query: dict) -> None:
        self._send(200, "text/plain", b"ok")

    @_get_route("map query failed")
    def _map(_query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/map - every fresh snapshot row as placed dots.

        A failed read is _answer's 503: the page shows its stale banner on
        failed polls, so a dead database reads as "stale", never a blank page.
        """
        return 200, map_read()

    @_get_route("family query failed")
    def _family(query: dict, ctx) -> tuple[int, dict]:
        """GET /api/family[?family=X] - a five, with enough to decide whether to look, and its craft phase (current phase, start and end times) and bounded craft-phase log.

        STILL NO NAME PARAMETER, which was the original rule here and is worth
        restating because this now takes a parameter at all. `family` is not a
        roster: it is a key matched against the set the DATABASE reports, and
        anything unrecognised falls back to the default. A caller cannot name
        a character, so this has not become a general character query wearing
        a friendly name - it has become a choice between families the server
        already knows about.
        """
        # A failed read answers 503 (_answer).
        # Same contract as /api/map: the tab shows its stale banner on a
        # failed poll and keeps the last cards it drew. A blank Family tab
        # is indistinguishable from a family who all logged out.
        names, chosen, known = _family_scope(query)
        payload = family.build_family(
            _fetch_family(names), GEO, names, _fetch_profiles(names))
        # The page builds one tab per family off these, so it never has to
        # be told in advance how many there are.
        payload["family"] = chosen
        payload["families"] = known
        payload["observers"] = family.build_observers(
            _fetch_family([director.WATCHER_NAME]), GEO, (director.WATCHER_NAME,))
        # Whether each streamed character's client is in the world: `present`
        # alone stays true for a character the world holds headless.
        _with_client_state(payload.get("members"))
        _with_client_state(payload["observers"])
        # The craft phase and its log (#2369): the bridge leaves them in the
        # memo store; a world without the store, or a request with no reader,
        # reads as no windows rather than a failed page.
        payload["craft_phase"] = _craft_phase_rows(ctx, chosen)
        return 200, payload

    @_get_route("wall query failed")
    def _wall(_query: dict, ctx) -> tuple[int, dict]:
        """GET /api/wall - the Watch wall: every family's streamed characters.

        TAKES NO PARAMETERS. The families come from the roster table and the
        streamed characters from family.broadcast_url, so there is nothing a
        caller could steer. One snapshot read and one profile read cover
        every family; each family is still built on its own rows, because
        build_family finds a family's leader by guid among the rows it is
        handed and a merged set would hand one family the other's leader.
        """
        # A failed read answers 503 (_answer). The same contract as
        # /api/family: the wall keeps the tiles it already has and says it
        # may be stale.
        rosters = FAMILIES.families()
        everyone = FAMILIES.names()
        rd = getattr(ctx, "read", None)
        rows = _fetch_family(everyone, rd=rd)
        profiles = _fetch_profiles(everyone, rd=rd)
        built = []
        for key, names in rosters.items():
            mine = [r for r in rows if r["name"] in names]
            built.append((key, family.build_family(
                mine, GEO, names, {n: profiles[n] for n in names if n in profiles})))
        all_names = everyone + [director.WATCHER_NAME]
        try:
            facts = fetch_now_facts(all_names, rd=rd)
        except (pymysql.err.MySQLError, realmread.Gap, OSError):
            # The tiles still draw; each says its sentence is unavailable.
            log.exception("wall status feed failed")
            facts = False
        observers = family.build_observers(
            _fetch_family([director.WATCHER_NAME], rd=rd), GEO, (director.WATCHER_NAME,))
        # The client state rides on each streamed card into the wall's members,
        # where the Now page reads it (clientstate.py).
        for _key, built_payload in built:
            _with_client_state(built_payload.get("members"))
        _with_client_state(observers)
        # The roster's re-read of an Idle member (#2192): batched once across
        # every Idle tile on the wall, reusing the request's realm reader.
        try:
            if rd is not None:
                reread = v2_members.idle_rereader(rd, all_names)
                payload = watchwall.build_heads(
                    built, observers, facts=facts, reread=reread)
            else:
                with realmread.Session(_connect) as fallback_rd:
                    reread = v2_members.idle_rereader(fallback_rd, all_names)
                    payload = watchwall.build_heads(
                        built, observers, facts=facts, reread=reread)
        except (pymysql.err.MySQLError, realmread.Gap, OSError):
            log.exception("wall idle re-read failed")
            payload = watchwall.build_heads(built, observers, facts=facts)
        return 200, payload

    def _auras(self, query: dict) -> None:
        """GET /api/auras - current aura samples for the fixed family rosters.

        This endpoint deliberately takes no character or family selector. The
        only targets are names read from the server-owned family roster. Its
        ROUTE_META window keeps this live probe separate from the fast snapshot
        polling performed by /api/family and /api/wall.
        """
        if query:
            self._send(400, "application/json", b'{"error": "no query parameters accepted"}')
            return
        try:
            payload = _live_auras_payload(FAMILIES.families())
            self._send(200, "application/json", json.dumps(payload).encode())
        except (pymysql.err.MySQLError, OSError):
            log.exception("aura probe failed")
            self._send(503, "application/json", b'{"error": "aura sample unavailable"}')

    def _meter(self, query: dict) -> None:
        """GET /api/meter - each family's damage, healing and threat this fight.

        No selector, like /api/auras: the families come from the roster. One
        live probe per family, kept for its ROUTE_META window.
        """
        if query:
            self._send(400, "application/json", b'{"error": "no query parameters accepted"}')
            return
        try:
            payload = _live_meter_payload(FAMILIES.families())
            self._send(200, "application/json", json.dumps(payload).encode())
        except (pymysql.err.MySQLError, OSError):
            log.exception("meter probe failed")
            self._send(503, "application/json", b'{"error": "meter unavailable"}')

    @_get_route("armory query failed")
    def _armory(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/armory - what the five are wearing, and how they are specced.

        No name parameter, for the same reason /api/family takes none: WHO the
        family is belongs to bonds, and accepting a roster here would turn this
        into a general character query wearing a friendly name.
        """
        # A failed read answers 503 (_answer).
        # Same contract as every other poll: the tab keeps the grid it has
        # already drawn and says it may be stale. A blank Armory tab reads
        # as "they are wearing nothing", which is a worse lie than silence.
        # BOTH FAMILIES, from the roster, never from the request.
        groups = list(FAMILIES.families().items())
        names = [n for _key, group in groups for n in group]
        fetched = _fetch_armory(names)
        # WHERE each worn item was first seen worn, from the same equip
        # record the Chronicle reads and by the same rule. The adapter
        # hands over rows; recap decides which row is the first one, what
        # the place is called and what to say when there is no row at all.
        equip_rows = fetched.pop("equip_event_rows")
        payload = armory.build_armory(**fetched, book=BOOK, items=ITEMS,
                                      families=groups,
                                      guild_sizes=_fetch_guild_sizes(names))
        payload["provenance"] = recap.provenance_index(
            equip_rows, fetched["equipment_rows"], achievements.MAP_NAMES,
            ZONE_NAMES)
        return 200, payload

    @_get_route("raid goals query failed")
    def _raidgoals(_query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/raidgoals - what the guild still needs before it can raid.

        NO PARAMETERS AT ALL, and that is the shape of the view rather than an
        omission: it asks one question about one raid for the whole roster, so
        there is nothing for a caller to steer. WHO the roster is belongs to
        bonds and to the world's own guild tables, exactly as /api/armory and
        /api/family refuse a name.
        """
        # A failed read answers 503 (_answer).
        # Same contract as every other poll: the tab keeps what it has
        # drawn and says it may be stale. A blanked list here would read
        # as "there is nothing left to farm", which is the one claim this
        # view must never make by accident.
        fetched = _fetch_raidgoals()
        families = fetched.pop("families")
        attuned = fetched.pop("attuned_rows")
        quest_rows = fetched.pop("quest_rows")
        min_level = fetched.pop("min_level")
        guild_rows = fetched.pop("guild_rows")
        supply = fetched.pop("supply")
        snapshots = _metric_snapshots()
        prep = fetched.pop("preraid")
        list_items = fetched.pop("list_items")
        level_rows = fetched.pop("level_rows")
        # ONE CARD PER GUILD. raidgoals counts one roster at a time, so it
        # is handed one guild's rows and that guild's family as the
        # fallback; handed both guilds at once it would see a family split
        # across two guilds and count neither.
        cards = []
        for group in raidready.group_guilds(guild_rows, families):
            goals = raidgoals.build_raidgoals(
                **fetched, guild_rows=group["rows"],
                roster=group["family_names"])
            cards.append(raidready.build_guild(
                group, fetched["char_rows"], fetched["worn_rows"],
                attuned, min_level, goals, quest_rows=quest_rows,
                holding_rows=fetched["holding_rows"],
                item_rows=list_items, level_rows=level_rows,
                supply=dict(supply.get(group["guildid"]) or {},
                            snapshots=snapshots),
                preraid=preraid.family_view(
                    list(group["family_names"]), **prep)))
        payload = raidready.build_readiness(cards)
        return 200, payload

    @_get_route("loot query failed")
    def _loot(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/loot - the story of every notable item, newest first.

        Both guilds in one list, because an item can cross between families
        and its story should not be cut in half at the border. Every sentence
        comes from lootstory; the page draws them.
        """
        # A failed read answers 503 (_answer).
        # The Chronicle keeps the list it has drawn and says it may be
        # stale, like every other poll on the page.
        return 200, loot_read(_ctx, include_council=True)

    @_get_route("thought query failed")
    def _thoughts(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/thoughts?name=X&before=<id>&limit=N - one page, newest first.

        A failed read answers 503 (_answer)."""
        name = query.get("name", [""])[0]
        if not _NAME_RE.fullmatch(name):
            return 400, {"error": "not a character name"}
        raw_before = query.get("before", [""])[0]
        if raw_before and not _row_id(raw_before):
            # Silently ignoring a malformed cursor would restart the page at
            # the newest thought and read as "history ends here".
            return 400, {"error": "bad cursor"}
        limit = chat.page_size(query.get("limit", [""])[0])
        fetched = _fetch_thoughts(name, int(raw_before) if raw_before else None, limit)
        if fetched is None:
            return 404, {"error": "no such character"}
        rows, db_now = fetched
        return 200, chat.build_timeline(name, rows, db_now, limit)

    def _chat_party(self, query: dict) -> None:
        """GET /api/chat/party?family=<key>&after=<id> - lines to read aloud.

        Without `after` it answers only where the chat ends, so switching the
        reader on never reads the last three hours aloud. With it, the
        family's party and raid lines since that row, one per utterance
        (partyvoice.feed), each with its speaker's voice.

        The family scope stays outside _answer: it was never inside this
        read's catch, so a roster read that fails is not this route's 503.
        """
        names, _chosen, _known = _family_scope(query)

        def read(query: dict, _ctx) -> tuple[int, dict]:
            raw_after = query.get("after", [""])[0]
            if raw_after and not _row_id(raw_after):
                return 400, {"error": "bad cursor"}
            if not raw_after:
                return 200, {"rows": [], "after": _fetch_chat_newest()}
            after = int(raw_after)
            return 200, partyvoice.feed(_fetch_chat_party(names, after), after)

        _answer(self, read, query, "party chat query failed")

    @_get_route("guild trade crafts query failed", separators=(",", ":"))
    def _trade_crafts(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/trades?skill=<id>[&family=<key>] - one profession's crafts.

        THE ONE OPT-IN PARAMETER THIS ENDPOINT HAS, and it keeps the property
        the plain form has: nothing a caller sends reaches SQL. The id is
        compared with the keys of craftbook.json, which this process loaded at
        start, and `family` with the keys the roster produced; anything else
        is a 400 (tradespec.parse_skill, parse_family); a bad skill never
        reaches the database at all.
        The same whole-world reads run as for the plain form, filtered in
        Python, so the cost of a profession is the cost of the page. The list
        is sent compact (separators), and a failed read is _answer's 503.
        """
        skill, error = tradespec.parse_skill(query, CRAFTBOOK)
        if error:
            return 400, {"error": error}
        sides = _faction_sides()
        wanted, error = tradespec.parse_family(
            query, [side["family"] for side in sides])
        if error:
            return 400, {"error": error}
        fetched = _fetch_guildcraft(
            [(side["family"], side["names"]) for side in sides])
        crafts = fetched.pop("craft_rows")
        per_family = fetched.pop("families")
        built = []
        for side in sides:
            if wanted and side["family"] != wanted:
                continue
            mine = per_family[side["family"]]
            payload = tradespec.build_craft_list(
                skill, CRAFTBOOK, crafts, mine["skill_rows"],
                mine["spell_rows"], mine["member_rows"], side["names"],
                fetched["recipe_rows"], fetched["trainer_rows"],
                fetched["vendor_rows"], fetched["drop_rows"],
                fetched["quest_rows"], achievements.MAP_NAMES, GEO)
            payload["family"] = side["family"]
            built.append(payload)
        # ONE FAMILY'S LIST, flat: the page always names the family it
        # is drawing, and with none named the first (Alliance) answers.
        return 200, built[0]

    def _trades(self, query: dict) -> None:
        """GET /api/trades - who can make what, and where the rest comes from.

        NO PARAMETERS AT ALL, and that is the shape of the view rather than an
        omission: it asks about every trade and every recipe in the world at
        once, so there is nothing for a caller to steer and no id to validate.
        WHO the guild is belongs to bonds and to the world's own guild table,
        exactly as /api/armory and /api/family refuse a name. The single
        exception is `skill`, which asks for one profession's crafts and is
        answered by `_trade_crafts`, where it is validated against the
        craftbook before anything else happens.
        """
        if "skill" in query:
            self._trade_crafts(query)
            return
        self._guild_trades(query)

    # The plain /api/trades, the form without `skill` (_trades picks).
    @_get_route("guild trades query failed")
    def _guild_trades(_query: dict, _ctx) -> tuple[int, dict]:
        # A failed read answers 503 (_answer).
        # Same contract as every other poll: the tab keeps what it has
        # drawn and says it may be stale. A blanked list reads as "the
        # guild can make nothing and needs nothing", which is a far
        # stronger claim than "this one read failed".
        # ONE GUILD PER FAMILY, Alliance first: Cave's trades on the left
        # and Bonkers' on the right. Before this the tab was bonds' one
        # family and its guild, and the Horde guild had no trades page.
        sides = _faction_sides()
        fetched = _fetch_guildcraft(
            [(side["family"], side["names"]) for side in sides])
        # LIFTED OUT BEFORE THE SPLAT. These rows answer tradespec's two
        # questions (what rank does a craft ask for, which specialization
        # gates it) and are not a build_guildcraft argument; leaving them in
        # would be a TypeError on every poll.
        crafts = fetched.pop("craft_rows")
        per_family = fetched.pop("families")
        roster_rows = fetched.pop("roster_rows")
        built = []
        for side in sides:
            roster = side["names"]
            mine = per_family[side["family"]]
            # Only this family's assignments: the roster column names
            # characters, and the other family's are not this guild's.
            ours = set(roster)
            assigned = [r for r in roster_rows if r.get("name") in ours]
            payload = guildcraft.build_guildcraft(
                **mine, **fetched, roster_rows=assigned, icons=ITEMS.icons,
                book=ITEMS, roster=roster, names=achievements.MAP_NAMES,
                geo=GEO)
            # THE SECOND HALF OF THE VIEW, and it is built from the SAME
            # rows rather than from a second read. guildcraft answers "what
            # can the guild make and where does a missing recipe come
            # from"; this answers "how far along the whole road are we, and
            # who is first in line". They are separate modules because they
            # are separate questions, and one payload because they are one
            # tab.
            payload["goal"] = tradespec.build_tradespec(
                CRAFTBOOK, crafts, mine["skill_rows"],
                mine["spell_rows"], mine["member_rows"], roster)
            payload.update(family=side["family"], faction=side["faction"],
                           heading=side["heading"])
            built.append(payload)
        # The top level is the first family's (Alliance), for a page that
        # predates the list; the page draws `families`.
        payload = dict(built[0])
        payload["families"] = built
        return 200, payload

    @_get_route("run timeline query failed")
    def _run_timeline(_query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/runtimeline - each family's recent dungeon runs, step by step.

        No parameters: the families come from the roster.
        """
        # A failed read answers 503 (_answer).
        # The tab keeps what it has drawn and says it may be stale.
        fetched = _fetch_run_timeline()
        payload = runtimeline.build_run_timeline(
            fetched["rows"], fetched["families"], present=fetched["present"],
            deaths=fetched["deaths"], bosses=fetched["bosses"],
            zones=ZONE_NAMES, reports=fetched["reports"],
            clips=fetched.get("clips"), path_of=_clip_path)
        return 200, payload

    @_get_route("recap query failed")
    def _recap(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/recap[?map=N] - what is happening in there right now, and
        what can drop where.

        `map` is the only parameter, it is a dungeon map id, and it is parsed
        to an int here and bound by the driver below. Anything unparseable is
        dropped rather than rejected: the recap of the live run is still the
        right answer to a request with a broken query string, and a 400 would
        blank a tab over a typo in a URL somebody pasted.
        """
        # ONLY A MAP THIS SITE ALREADY NAMES. `?map=1` is Kalimdor, and both
        # world reads below would then scan a whole continent's spawn table on
        # an endpoint that takes no auth and is polled every thirty seconds.
        # achievements.MAP_NAMES is the list of dungeons this site knows, so
        # it is the allowlist; anything else falls back to the live run's map
        # rather than being rejected, because the recap is still the right
        # answer to a request with a bad query string and a 400 would blank
        # the tab over a typo in a pasted URL.
        asked = query.get("map", [None])[0]
        map_id = int(asked) if asked and _row_id(asked) else None
        if map_id not in achievements.MAP_NAMES:
            map_id = None
        # A failed read answers 503 (_answer).
        # Same contract as every other poll: the tab keeps what it has
        # drawn and says it may be stale. A blank recap reads as "nothing
        # is happening", which is the one thing this view exists to answer.
        # ONE RECAP PER FAMILY, Alliance first. Each is built from that
        # family's own runs and its own five, so a Horde run is drawn
        # with the Horde party and the loot board weighs drops against
        # the family that would wear them.
        recaps = []
        for side in _faction_sides():
            built = Handler._recap_for(map_id, side["names"])
            built.update(family=side["family"], faction=side["faction"],
                         heading=side["heading"])
            recaps.append(built)
        # The top level is the family with a live run (the first, when
        # both are in), else the first: what a page that predates the
        # families list draws, and never the wrong party for the run.
        live = [r for r in recaps if r.get("live")]
        payload = dict((live or recaps)[0])
        payload["families"] = recaps
        return 200, payload

    @staticmethod
    def _recap_for(map_id: int | None, names: list[str]) -> dict:
        """One family's recap and loot board, from that family's rows."""
        fetched = _fetch_recap(map_id, names)
        board_map = fetched.pop("board_map")
        board_encounters = fetched.pop("board_encounter_rows")
        item_rows = fetched.pop("item_rows")
        loot_rows = fetched.pop("loot_rows")
        char_rows = fetched.pop("char_rows")
        equipped_rows = fetched.pop("equipped_rows")
        skill_rows = fetched.pop("skill_rows")
        payload = recap.build_recap(
            roster=names,
            items={int(row["entry"]): row for row in item_rows},
            icons=ITEMS.icons, book=ITEMS,
            dungeons=achievements.MAP_NAMES,
            zones=ZONE_NAMES, **fetched)
        payload["board"] = recap.build_lootboard(
            board_map, achievements.MAP_NAMES.get(board_map,
                                                  places.map_name(board_map)),
            board_encounters, loot_rows, char_rows, equipped_rows,
            ITEMS.icons, names, skill_rows, ITEMS)
        return payload

    @_get_route("council query failed")
    def _council(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/council - the last sitting, what it carried, where next.

        Deliberately BELOW the thought handler and ABOVE the wealth one. Four
        suites slice this class by handler name - the Family and Armory ones
        end at the thought handler, the Wealth and current-goal ones run from
        theirs to the POST dispatcher - and this gap is the only window none
        of them claims. Naming those boundaries in full here would be worse
        than useless: the slices are taken by string index, so a docstring
        that spells one out becomes the boundary.

        The Chronicle's own builder is called here to supply what the family
        has watched drop, rather than the prospects panel re-deriving it: which
        run a drop belongs to is a question achievements.py already answers,
        and a second answer to it here would be free to disagree about the
        only knowledge this view can honestly report.

        No name parameter, like every other family endpoint: WHO the family is
        belongs to bonds.
        """
        # A failed read answers 503 (_answer).
        # Same contract as every other poll: the view keeps the transcript
        # it has drawn and says it may be stale. A blanked council reads as
        # "the family has stopped talking", which is a far stronger claim
        # than "this one read failed".
        cards = _cards_for_council()
        payload = council.build_council(**_fetch_council(), cards=cards)
        return 200, payload

    @_get_route("eye query failed")
    def _eye(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/eye - the server rollup, tier by tier, honestly.

        Beside the council handler, in the same unclaimed window and for the
        same reason.

        No name parameter: this asks about the realm as one thing, and the one
        roster clause it does have comes from bonds.
        """
        # A failed read answers 503 (_answer).
        # Blanking this one would be the worst failure on the page: a
        # rollup that exists to say what is NOT real, rendering empty,
        # reads as a realm where nothing is real at all.
        payload = eye_reading()
        # The watch wall's own tiles, so the watched set and the live flag are
        # the page's, built with no snapshot rows (only names and URLs are used).
        wall = watchwall.build_heads(
            [(key, family.build_family([], GEO, names, {}))
             for key, names in FAMILIES.families().items()],
            family.build_observers([], GEO, (director.WATCHER_NAME,)))["wall"]
        with _FRAMES_LOCK:
            frame_at = {n: r.get("frame_at") for n, r in _FRAMES.items()}
        with _VIEW_SEEN_LOCK:
            seen = dict(_VIEW_SEEN)
            segments = dict(_VIEW_SEGMENT)
        recorder_at = {t["name"]: seen[family.broadcast_path(t["name"])]
                     for t in wall["tiles"]
                     if family.broadcast_path(t["name"]) in seen}
        segment_at = {t["name"]: segments[family.broadcast_path(t["name"])]
                      for t in wall["tiles"]
                      if family.broadcast_path(t["name"]) in segments}
        payload["tiles"] = eye.build_tiles(
            wall["tiles"], frame_at, recorder_at, time.time(), segment_at)
        return 200, payload

    @_get_route("wealth query failed")
    def _wealth(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/wealth - what the five are carrying, and what it is worth.

        Deliberately BELOW _thoughts rather than beside _armory: the Armory
        tab's suite slices this class from `def _armory` to `def _thoughts`
        and asserts about everything it finds in that window, so a second
        handler dropped into it would be read as part of the Armory's own
        contract.

        No name parameter, for the same reason /api/family and /api/armory
        take none: WHO the family is belongs to bonds, and accepting a roster
        here would turn this into a general character query wearing a
        friendly name.
        """
        # A failed read answers 503 (_answer).
        # Same contract as every other poll: the view keeps the bags it
        # has already drawn and says they may be stale. A blank wealth
        # panel reads as "they own nothing", and an empty bag grid reads
        # as "they have plenty of room", which is the exact opposite of
        # the finding this view exists to surface.
        # Both families, from the roster, never from the request.
        groups = list(FAMILIES.families().items())
        names = [n for _key, group in groups for n in group]
        payload = wealth.build_wealth(**_fetch_wealth(names), icons=ITEMS.icons,
                                      families=groups)
        payload["guild_routes"] = _fetch_guild_routes()
        payload["loot_council"] = _fetch_loot_council_view()
        lootcouncil.annotate_tips(payload, payload["loot_council"]["by_guid"])
        # WHERE EACH KEPT STACK GOES AND WHY (#320), per family.
        for _key, group in groups:
            bankpolicy.annotate_tips(payload, _fetch_bank_policy(group))
        return 200, payload

    @_get_route("needs query failed")
    def _needs(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/needs - what the five need, and what is being done about it.

        Deliberately BELOW _thoughts and beside _wealth, for exactly the
        reason _wealth gives for being there: the Armory tab's suite slices
        this class from `def _armory` to `def _thoughts` and reads everything
        it finds as the Armory's own contract, so a handler dropped into that
        window is read as part of a feature it has nothing to do with.

        Takes the same family key as /api/family and /api/questlog, resolved
        by _family_scope; never a name. Without it the second family's tab
        showed the first family's bags and bonds.
        """
        # A failed read answers 503 (_answer).
        # Same contract as every other poll: the view keeps the bars it
        # has already drawn and says they may be stale. A blank needs
        # panel reads as "there is nothing wrong with any of them", which
        # is the one claim this view exists to be able to disprove.
        names, chosen, known = _family_scope(query)
        payload = needs.build_needs(**_fetch_needs(names), roster=names)
        payload["family"] = chosen
        payload["families"] = known
        return 200, payload

    @_get_route("agenda query failed")
    def _agenda(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/agenda - what the family is trying to do right now.

        Below _wealth for the same reason _wealth is below _thoughts: the
        Family tab's suite slices this class from `def _family` to
        `def _thoughts` and the Armory's from `def _armory` to the same place,
        so a handler dropped into either window is read as part of a contract
        it has nothing to do with.

        Takes the family key, like /api/family, and never a name: the key is
        matched against the roster table by _family_scope. Without it the
        banner read every family's rows as one family. It still asks about a
        family as one thing - a per-character agenda is the split it exists
        to report.
        """
        # A failed read answers 503 (_answer).
        # Same contract as every other poll, and it matters more here than
        # anywhere else on the page. This banner is the first thing read
        # and the most confidently worded; blanking it on a failed poll
        # would read as "the family has no goal", and replacing it with a
        # cheerful default would be the page inventing one. So the last
        # good answer stays up and the page marks it stale.
        names, chosen, known = _family_scope(query)
        rows = _fetch_agenda(names)
        payload = agenda.build_agenda(**rows, members=names)
        if payload["stalled"]:
            # A STALLED family names its hold: the leader's own reading,
            # the sentence the wall prints for him (agenda.stall_blocker).
            payload = agenda.build_agenda(
                **rows, members=names, leader_now=_leader_now(payload["leader"]))
        payload["family"] = chosen
        payload["families"] = known
        # THE FAMILY'S CAMPAIGN QUEUE (#209), first under the headline:
        # "Queue: Ragefire Chasm 12 of 50, then Wailing Caverns 50."
        queue = _fetch_queue_views().get(chosen or "")
        payload["queue"] = queue or campaignqueue.view([], None, chosen or "")
        if payload["queue"]["line"]:
            payload["detail"] = [payload["queue"]["line"],
                                 *(payload.get("detail") or [])]
        return 200, payload

    def do_POST(self):  # noqa: N802 (stdlib naming)
        route = self.path.split("?", 1)[0]
        handler = self.POST_ROUTES.get(route)
        if handler is None:
            self._send(404, "text/plain", b"not found")
            return
        if route in OPERATOR_ROUTES and not v2_operator.enabled():
            self._send(403, "application/json",
                       b'{"error": "operator actions are off on this deployment"}')
            return
        handler(self)

    @_get_route("questlog query failed")
    def _questlog(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/questlog[?family=X] - what each of a family is working on.

        BELOW do_POST, because it takes the family key: the suites for the
        Armory and the Wealth view
        each read a run of handlers above this as endpoints that take no
        query at all.

        The family key is the same one /api/family takes, matched against
        the families the roster table reports, and an unknown key falls back
        to the default. No name reaches the SQL from the request. Before this
        read the key, every family's tab was handed the first family's board.
        """
        # A failed read answers 503 (_answer).
        # Same contract as every other poll: the tab keeps the logs it has
        # already drawn and says they may be stale. A blank quest log
        # reads as "they have nothing to do", which is the opposite of
        # what this view exists to report.
        names, chosen, known = _family_scope(query)
        payload = questlog.build_questlog(**_fetch_questlog(names), roster=names)
        payload["family"] = chosen
        payload["families"] = known
        return 200, payload

    def _chat_post(self) -> None:
        """POST /api/chat - the Overseer speaks, and one character answers.

        Routing used to live in here alongside the body checks; splitting
        them is what let do_POST become a lookup.
        """
        request = self._read_json_body()
        if request is None:
            return
        name = request.get("name") if isinstance(request.get("name"), str) else ""
        raw_text = request.get("text") if isinstance(request.get("text"), str) else ""
        if not _NAME_RE.fullmatch(name):
            self._send(400, "application/json", b'{"error": "not a character name"}')
            return
        text = chat.clean_message(raw_text)
        if not text:
            self._send(400, "application/json", b'{"error": "say something"}')
            return
        if not _CHAT_CALLS.acquire(blocking=False):
            self._send(429, "application/json",
                       b'{"error": "the inner voice is busy; try again shortly"}')
            return
        try:
            self._chat(name, text)
        except Exception:
            # Only the database can land here (the LLM leg is caught below
            # and degrades); same contract as every other endpoint.
            log.exception("chat failed for %s", name)
            self._send(503, "application/json", b'{"error": "world unreachable"}')
        finally:
            _CHAT_CALLS.release()

    def _chat(self, name: str, text: str) -> None:
        grounding = _fetch_chat_grounding(name)
        if grounding is None:
            self._send(404, "application/json", b'{"error": "no such character"}')
            return
        # The human's words persist BEFORE the model is asked anything: an
        # LLM outage, a timeout, even a crash must never lose what the
        # Overseer said. This is also what makes the exchange visible on
        # Discord - one mind, one stream, whichever surface spoke.
        _insert_thought(name, "chat", chat.overseer_line(text))
        snapshot = grounding["snapshot_row"]
        if snapshot is None:
            # Exists, but not in the fresh snapshot: logged out. Saying so
            # is honest; inventing a reply from a body that is not in the
            # world is not.
            self._send(200, "application/json", json.dumps({
                "present": False,
                "say": f"{name} is not in the world right now.",
            }).encode())
            return
        prompt = chat.build_chat_prompt(
            name=snapshot["name"],
            level=snapshot["level"],
            race_name=_MAP_RACE_NAMES.get(snapshot["race"], "creature"),
            class_name=MAP_CLASS_NAMES.get(snapshot["class"], "adventurer"),
            zone=GEO.zone_name(snapshot["map_id"], snapshot["pos_x"], snapshot["pos_y"]),
            personality=snapshot["personality"],
            health=snapshot["health"],
            max_health=snapshot["max_health"],
            in_combat=bool(snapshot["in_combat"]),
            recent=grounding["recent"],
            text=text,
        )
        degraded = False
        try:
            decision = chat.parse_reply(_ask_llm(prompt))
        except Exception:
            # An unreachable inner voice degrades to a persisted, honest
            # line - never a 500 with the Overseer's message swallowed.
            log.exception("inner voice unreachable for %s", name)
            decision = voice.Decision(None, chat.outage_line(name))
            degraded = True
        _insert_thought(name, "chat", decision.say)
        # None when the voice picked no command, which is an ordinary answer:
        # the reply below always carries the key, so a caller can tell "no
        # order was queued" from "an order was queued and I lost the id".
        row_id = None
        if decision.command is not None:
            # voice.parse_decision already gated this string; the web
            # surface delivers it down the same road as Discord.
            row_id = _insert_command(name, decision.command, WEB_SOURCE)
            log.info("web chat queued command %s for %s: %s", row_id, name, decision.command)
        self._send(200, "application/json", json.dumps({
            "present": True,
            "say": decision.say,
            "command": decision.command,
            "degraded": degraded,
            # THE ROW ID, so a caller can follow what became of the order
            # instead of assuming. Queued is not delivered, and delivered is
            # not applied; the decree console reads all three off the row
            # this names (tracker-87655cde).
            "command_id": row_id,
        }).encode())

    @_get_route("decree query failed")
    def _decree(_query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/decree - the console's own state, fully decided.

        BELOW the chat handler and above the watch one, which is the one
        gap in this class no other endpoint suite claims: the Family, Armory,
        Wealth and current-goal windows all end at the thoughts handler or at
        do_POST, and the watch window starts below this. Those suites slice
        this file on the literal string "def <name>", which is why no name
        above is written that way.

        No name parameter, like every other family endpoint: a job is
        family-wide by construction and a campaign belongs to one party, so a
        per-character console would answer a question this view does not ask.
        """
        # A failed read answers 503 (_answer). Same contract as every other
        # poll, and it matters here for a particular reason: this console
        # exists to say what is real. A blanked card would read as "no job is
        # set" and a cheerful default would be the page inventing an order
        # nobody gave, so the last good answer stays up and the page marks it
        # stale.
        payload = decree.build_console(**_fetch_decree())
        payload["jev"] = _fetch_jev_view()
        return 200, payload

    def _decree_post(self) -> None:
        """POST /api/decree - the console gives an order.

        VALIDATES NOTHING ITSELF, which is the rule this whole view is built
        on. The body and the roster go to decree.plan_order; back comes either
        a refusal with a reason or a concrete list of rows to insert and
        columns to set. There is no `if` here about job modes, campaign
        numbers or character names, and there must not be one.

        THE REFUSAL IS A 400 AND CARRIES THE MODULE'S OWN SENTENCE, printed
        verbatim: a status code alone would have the browser composing an
        explanation of a system it knows nothing about.
        """
        request = self._read_json_body()
        if request is None:
            return
        try:
            # THE LOCK COVERS THE PLAN AND THE WRITES AND NOTHING ELSE. A
            # _send inside it would hold every other order behind one slow
            # socket, which is a queue nobody asked for on a page polled every
            # ten seconds.
            with _DECREE_LOCK:
                with _mysql_lock(_DECREE_DB_LOCK, _DB_LOCK_TIMEOUT_SECONDS):
                    _note_module_crossing()
                    roster_rows = _fetch_roster_rows()
                    members, guild_names = (
                        _fetch_guild_members(request.get("guild"))
                        if request.get("section") == decree.MUSTER
                        else ([], {})
                    )
                    facts = (
                        _fetch_guildrun_facts(request.get("guild"))
                        if request.get("section") == decree.GUILDRUN
                        else {}
                    )
                    talk_facts = (
                        _fetch_talk_facts(request.get("text"), roster_rows)
                        if request.get("section") == decree.TALK
                        else {}
                    )
                    order = decree.plan_order(request, roster_rows, members, guild_names,
                                              guild_facts=facts, talk_facts=talk_facts)
                    changed = 0 if order.refusal else _apply_order(order)
            if order.refusal:
                log.info("decree: refused section=%r", order.section)
                self._send(400, "application/json", json.dumps({
                    "error": order.refusal, "section": order.section,
                }).encode())
                return
            # An accepted order must show on the next poll, so the shared GET
            # answer built before it is dropped rather than served stale for
            # its window (#3624). A refusal wrote nothing and keeps it.
            SHARED_READS.discard(_shared_key("/api/decree", {}))
            talk_order = getattr(order, "talk", None)
            if talk_order is not None:
                SHARED_READS.discard(_shared_key("/api/v2/run-orders", {}))
            log.info("decree: section=%s asked=%d changed=%d",
                     order.section, order.asked, changed)
            result = decree.order_result(order, changed)
            if talk_order is not None:
                result["order"] = {
                    "family": talk_order.family,
                    "keyword": talk_order.keyword,
                    "dungeon": talk_order.dungeon,
                    "party": list(talk_order.party),
                    "extra_members": list(talk_order.extra_members),
                    "text": talk_order.text,
                    "state": "unrecorded" if talk_order.unrecorded else "accepted",
                }
                if talk_order.unrecorded:
                    # NOT ANSWERED AS ACCEPTED (#4623): with no record the page
                    # cannot follow the run, and no finding is made of it.
                    result["note"] = "%s %s" % (result["note"], talkorder.UNRECORDED)
            self._send(200, "application/json", json.dumps(result).encode())
        except LockNotAcquiredError:
            log.warning("decree order refused: lock %r busy", _DECREE_DB_LOCK)
            self._send(503, "application/json", b'{"error": "order busy, retry"}')
        except Exception:
            # Same contract as every other endpoint, and it matters on a write
            # more than on a read: a console that reported an order it could
            # not place would be the exact failure this view is named after.
            log.exception("decree order failed")
            self._send(503, "application/json", b'{"error": "world unreachable"}')

    def _watch_state(self, query: dict) -> None:
        """GET /api/watch?name=X - is anyone watching, and how do they look?

        Also the SWEEP. A viewer who closed the tab sends nothing ever again,
        so nothing they do can end their stream - something else has to
        notice. Every read of this endpoint expires whatever has gone quiet,
        and the server's own sweeper does the same on a timer, so a stream
        expires even when nothing is reading this.
        """
        name = query.get("name", [""])[0]
        try:
            rows = _fetch_streams()
            expired = stream_expire(rows, time.time())
            if expired:
                log.info("stream: expiring %d stale row(s): %s",
                         len(expired), ", ".join(expired))
        except Exception:
            log.exception("stream state read failed")
            self._send(503, "application/json", b'{"error": "world unreachable"}')
            return
        mine = next((r for r in rows if r.get("character") == name), None)
        now = time.time()
        payload = {
            "channels_in_use": stream.channels_in_use(rows),
            "max_channels": stream.MAX_CHANNELS,
            "heartbeat_seconds": stream.HEARTBEAT_SECONDS,
            # How long a login HONESTLY takes, so the page can show the wait
            # against a stated budget rather than an unexplained spinner. The
            # number belongs to the lifecycle, not to the page: hard-coding
            # "45-60s" in HTML would drift the day the agent gets faster.
            "startup_seconds": stream.STARTUP_SECONDS,
            "watching": None,
            # Why the last attempt stopped, while that is still news. The
            # agent answers a request it cannot honour by ending the row with
            # a reason, so this is the ONLY path that reason has to a screen.
            "outcome": stream.outcome_of(mine, now) if mine else None,
        }
        if mine and mine.get("state") in stream.OCCUPIES_A_CLIENT:
            payload["watching"] = {
                "state": mine.get("state"),
                "mode": mine.get("mode"),
                "detail": mine.get("detail") or "",
                "delivery": stream.delivery_of(mine),
                # The two clocks a waiting viewer needs. `waited_seconds` is
                # measured from requested_at (the heartbeat rewrites last_seen
                # every ten seconds and would read "3s" for the whole minute);
                # `unclaimed` separates a slow login from nothing running on
                # the box at all, which look identical on screen and are fixed
                # in entirely different places.
                "waited_seconds": stream.waited_seconds(mine, now),
                "unclaimed": stream.looks_unclaimed(mine, now),
            }
        self._send(200, "application/json", json.dumps(payload).encode())

    def _watch_post(self) -> None:
        """POST /api/watch - {name, mode, action}

        action=start  ask the Windows agent for a client
        action=beat   "still here" - the ONLY thing keeping the client alive
        action=stop   the viewer said so out loud
        """
        request = self._read_json_body()
        if request is None:
            return
        name = request.get("name") if isinstance(request.get("name"), str) else ""
        action = request.get("action") if isinstance(request.get("action"), str) else ""
        mode = request.get("mode") if isinstance(request.get("mode"), str) else "cam"
        if not _NAME_RE.fullmatch(name):
            self._send(400, "application/json", b'{"error": "not a character name"}')
            return
        if action not in ("start", "beat", "stop"):
            self._send(400, "application/json", b'{"error": "unknown action"}')
            return
        try:
            self._watch_act(name, action, mode)
        except Exception:
            log.exception("watch %s failed for %s", action, name)
            self._send(503, "application/json", b'{"error": "world unreachable"}')

    def _watch_act(self, name: str, action: str, mode: str) -> None:
        rows = _fetch_streams()
        stream_expire(rows, time.time())
        # NO ON-DEMAND CLIENT FOR A FAMILY CHARACTER (stream.family_client_refusal).
        # A heartbeat for one ends its row, so the agent tears down a client it
        # already launched, and a start is refused.
        refusal = stream.family_client_refusal(name, FAMILIES.names())
        if refusal and action != "stop":
            _stop_stream(name)
            log.info("stream: %s for %s refused - %s", action, name, refusal)
            self._send(409, "application/json",
                       json.dumps({"error": refusal}).encode())
            return
        if action == "beat":
            # Deliberately cheap and deliberately unconditional: a heartbeat
            # for a row that has already ended is not an error, it is a viewer
            # whose tab has not noticed yet.
            _touch_stream(name)
            self._send(200, "application/json", b'{"ok": true}')
            return
        if action == "stop":
            _stop_stream(name)
            self._send(200, "application/json", b'{"ok": true}')
            return
        allowed, why = stream.can_start(rows, name, mode)
        if not allowed:
            self._send(409, "application/json",
                       json.dumps({"error": why}).encode())
            return
        if not _character_exists_by_name(name):
            self._send(404, "application/json", b'{"error": "no such character"}')
            return
        _request_stream(name, mode)
        log.info("stream: requested %s for %s", mode, name)
        self._send(200, "application/json", b'{"ok": true, "state": "requested"}')

    def _frame_get(self, query: dict) -> None:
        """GET /api/frame?name=X - the last picture, or what went wrong.

        `meta=1` answers in JSON; without it the JPEG itself comes back, so
        the page can point an <img> straight at this.
        """
        name = query.get("name", [""])[0]
        if not _NAME_RE.fullmatch(name):
            self._send(400, "application/json", b'{"error": "not a character name"}')
            return
        with _FRAMES_LOCK:
            record = dict(_FRAMES.get(name) or {})
        if query.get("meta", [""])[0]:
            payload = frames.describe(record, time.time())
            self._send(200, "application/json", json.dumps(payload).encode())
            return
        jpeg = record.get("jpeg")
        if not jpeg:
            self._send(404, "application/json", b'{"error": "no frame yet"}')
            return
        self._send(200, "image/jpeg", jpeg)

    def _frame_post(self) -> None:
        """POST /api/frame?name=X&status=ok|black|failed[&detail=...]

        The frame and its status arrive in ONE request on purpose. Posting a
        picture and then its status separately is two chances for the panel to
        show an image with the wrong status attached.
        """
        if _FRAME_TOKEN:
            scheme, _, secret = (self.headers.get("Authorization") or "").partition(" ")
            if scheme.lower() != "bearer" or not hmac.compare_digest(
                secret.strip().encode(), _FRAME_TOKEN.encode()
            ):
                self._send(401, "application/json", b'{"error": "frame token required"}')
                return
        query = parse_qs(urlsplit(self.path).query)
        name = query.get("name", [""])[0]
        if not _NAME_RE.fullmatch(name):
            self._send(400, "application/json", b'{"error": "not a character name"}')
            return
        status = query.get("status", [frames.OK])[0]
        detail = query.get("detail", [""])[0]
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        allowed = (
            ("image/jpeg", "application/json")
            if status in (frames.BLACK, frames.FAILED)
            else ("image/jpeg",)
        )
        if ctype not in allowed:
            # A page on another origin can POST without a CORS preflight only
            # with a simple Content-Type (text/plain, form data). Refusing
            # simple types before reading the body blocks browser CSRF and lets
            # end_headers() close the connection when a body is unread.
            self._send(
                415,
                "application/json",
                b'{"error": "send image/jpeg or application/json"}',
            )
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > frames.MAX_FRAME_BYTES:
            self._send(413, "application/json", b'{"error": "frame too large"}')
            return
        body = self._read_body_within_deadline(length)
        if body is None:
            self._send(408, "application/json", b'{"error": "body not received in time"}')
            return
        if len(body) < length:
            self._send(400, "application/json", b'{"error": "body shorter than Content-Length"}')
            return
        why = frames.refusal(name, status, body, detail)
        if why:
            # A sentence, not a bare 400: the agent posting these runs on
            # another machine, and a refusal with no reason is the same dead
            # end as a capture that goes quiet.
            self._send(400, "application/json",
                       json.dumps({"error": why}).encode())
            return
        with _FRAMES_LOCK:
            _FRAMES[name] = frames.accept(_FRAMES.get(name), status, body,
                                          detail, time.time())
            while len(_FRAMES) > MAX_FRAMES:
                del _FRAMES[min(_FRAMES, key=lambda n: _FRAMES[n]["at"])]
        if status != frames.OK:
            log.info("frame: %s reported %s%s", name, status,
                     " - " + frames.clean_detail(detail) if detail else "")
        self._send(200, "application/json",
                   json.dumps(frames.describe(_FRAMES[name], time.time())).encode())

    def _clientstate_post(self) -> None:
        """POST /api/streamclient?name=X&state=connected|disconnected[&since=UNIX]

        The client host's watchdog, once a minute per streamed character: is
        its game client in the world (clientstate.py). No body. The answer is
        what a card will now say about that client.
        """
        query = parse_qs(urlsplit(self.path).query)
        name = query.get("name", [""])[0]
        if not _NAME_RE.fullmatch(name):
            self._send(400, "application/json", b'{"error": "not a character name"}')
            return
        state = query.get("state", [""])[0]
        why = clientstate.refusal(state)
        if why:
            self._send(400, "application/json", json.dumps({"error": why}).encode())
            return
        now = time.time()
        since = clientstate.parse_since(query.get("since", [""])[0], now)
        with _CLIENTS_LOCK:
            prior = _CLIENTS.get(name)
            _CLIENTS[name] = clientstate.accept(prior, state, since, now)
            while len(_CLIENTS) > MAX_FRAMES:
                del _CLIENTS[min(_CLIENTS, key=lambda n: _CLIENTS[n]["at"])]
            record = dict(_CLIENTS[name])
        if not prior or prior.get("state") != state:
            log.info("client: %s reported %s", name, state)
        self._send(200, "application/json",
                   json.dumps(clientstate.describe(record, now)).encode())

    def _restart_notice_post(self) -> None:
        """POST /api/restart-notice {"reason", "from", "until"} - a planned
        restart, announced in the overseer channel before its window (#2366).

        The roll automation calls this before a site-affecting restart. The
        entry is open to the private network, like the site's other machine
        entries; it is bounded by fixed words and the rate limit, not by a
        caller secret. _read_json_body checks the body's form only
        (application/json, bounded, on a deadline), not who calls. The times
        are ISO 8601 with a zone and the reason is one of
        restartnotice.REASONS, so the announcement's words are never the
        caller's. A new window waits restartnotice.MIN_GAP_SECONDS after the
        last storing and at most MAX_PER_DAY are stored in a day
        (limit_refusal, read from the rows under one lock so two calls at
        once cannot both pass); the same window sent again is a quiet yes.
        One memo row per window (INSERT IGNORE) keeps its posted flag, and
        the bridge says it once.
        """
        body = self._read_json_body()
        if body is None:
            return
        now = time.time()
        notice, why = restartnotice.parse(body, now)
        if notice is None:
            self._send(400, "application/json", json.dumps({"error": why}).encode())
            return
        subject = restartnotice.subject(notice)
        try:
            with _RESTART_NOTICE_LOCK, _connect() as conn, conn.cursor() as cur:
                cur.execute(restartnotice.READ_SQL, (restartnotice.KIND, now))
                stored = {str(row["subject"]): float(row["since"])
                          for row in cur.fetchall()}
                why = restartnotice.limit_refusal(stored, subject, now)
                if not why:
                    cur.execute(restartnotice.INSERT_SQL,
                                (restartnotice.KIND, subject,
                                 json.dumps(restartnotice.value(notice)),
                                 now, restartnotice.expires(notice, now)))
        except pymysql.err.MySQLError:
            log.exception("restart notice: the window could not be stored")
            self._send(503, "application/json", b'{"error": "world unreachable"}')
            return
        if why:
            self._send(429, "application/json", json.dumps({"error": why}).encode())
            return
        self._send(200, "application/json", json.dumps(
            {"ok": True, "line": restartnotice.line(notice)}).encode())

    @_get_route("party status query failed")
    def _party_status(_query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/party-status - one line the in-game addon can render.

        tracker-3c663ece. The party frames in five game clients say who the family
        are and nothing about what they are doing. This is the half of that
        answer no client can see for itself; the other half - dead, offline,
        out of sight, fighting, out of range - the addon observes and needs
        nothing from here.

        READS NOTHING THE AGENDA BANNER DOES NOT ALREADY READ. `_fetch_agenda`
        is reused whole rather than replaced by a thinner query of its own, for
        the same reason agenda.py adds no table: two surfaces querying the same
        family separately is two surfaces that can disagree about it, and every
        `overseer_*` read in there is already the realm reader's guarded
        rows() for 1146 and 1054.

        No name parameter. The line carries the whole roster because the addon
        renders the whole party, and a per-character endpoint would answer a
        question no viewer of a party frame is asking.

        BELOW _frame_post and above _read_json_body, which is the one window in
        this class no other endpoint suite slices: the Agenda, Armory,
        Questlog, Wealth, Decree and Watch suites each cut this file by their
        own handler's name, and a handler dropped inside one of those windows
        is read as part of a contract it has nothing to do with.
        """
        # A failed read answers 503 (_answer). Same contract as every other
        # poll. It matters particularly here: a blank line rendered as success
        # would blank five labels in the game and read as "nobody is doing
        # anything", which is a specific and alarming claim rather than the
        # absence of one.
        rows = _fetch_agenda()
        return 200, partystatus.build_push(
            roster_rows=rows["roster_rows"],
            run_rows=rows["run_rows"],
            event_rows=rows["event_rows"],
            now=rows["now"],
        )

    @_get_route("levelroute query failed")
    def _levelroute(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/levelroute[?family=X] - where the family levels, and next.

        The family key, never a name, resolved by _family_scope like every
        per-family panel. levelroute.page_view says it; this only reads.
        """
        # A failed read answers 503 (_answer).
        # The block keeps the route it has drawn and says it may be stale:
        # a blank route reads as "nowhere to go", which is not what a
        # failed read found out.
        names, chosen, known = _family_scope(query)
        payload = _fetch_levelroute(names, chosen or "")
        payload["family"] = chosen
        payload["families"] = known
        return 200, payload

    @_get_route("guild gear query failed")
    def _guild_gear(_query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/guildgear - every family-guild member's gear, one table.

        No parameters: it answers about the guilds the families are in and
        nothing else (guildgear.py has the rules)."""
        # A failed read answers 503 (_answer).
        payload = guildgear.build(_fetch_guild_gear())
        return 200, payload

    @_get_route("guild professions query failed")
    def _guild_professions(_query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/guildprofessions - every family-guild member's trades.

        No parameters, like /api/guildgear: it answers about the guilds the
        families are in and nothing else (armory.guild_professions)."""
        # A failed read answers 503 (_answer).
        return 200, armory.guild_professions(_fetch_guild_professions())

    @_get_route("guild routing query failed")
    def _guild_routing(_query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/guildrouting - the guild gear-routing dry run.

        No parameters: every member of the families' guilds, the
        bind-on-equip pieces sitting in the wrong bags and the guild
        banks, and who each should go to, judged by the equip pass's own
        scorer (gearrouting.py has the rules), plus an `execution` block
        saying what an executor would write for them. It moves nothing."""
        # A failed read answers 503 (_answer).
        payload = _fetch_guild_routing()
        return 200, payload

    @_get_route("armory member query failed")
    def _armory_member(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/armory/member?name=X - one guildmate's full profile.

        The same profile a family member gets, for one member of a family
        guild at a time. `name` must pass the world's name rule AND be on
        the roster of a family guild as the database reports it; anything
        else is a 404. This is what keeps it from being a general character
        query: the set it can answer about is the families' guilds. Any other
        failed read is _answer's 503.
        """
        wanted = query.get("name", [""])[0]
        if not FAMILIES.may_answer(wanted):
            return 404, {"error": "not a guild member"}
        fetched = _fetch_armory([wanted])
        fetched.pop("equip_event_rows")
        payload = armory.build_armory(**fetched, book=BOOK, items=ITEMS,
                                      families=[("", [wanted])])
        # Where each worn item came from (#371): gearorigin decides, from
        # the rows this reads. A failed read costs the tooltip its origin
        # line and nothing else: the sheet still draws.
        try:
            origin = gearorigin.origins(
                wanted, **_fetch_gear_origin(wanted), craftbook=CRAFTBOOK,
                zones=ZONE_NAMES)
        except Exception:
            log.exception("gear origin read failed for %s; the sheet "
                          "draws without origin lines", wanted)
            origin = {}
        return 200, {"member": payload["members"][0], "doll": payload["doll"],
                     "origin": origin}

    @_get_route("upgrades query failed")
    def _upgrades(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/upgrades?name=X - one guildmate's gear against their spec's lists.

        The upgrade tracker (#541). The same gate as /api/armory/member: `name`
        must pass the world's name rule AND be on the roster of a family guild
        as the database reports it; anything else is a 404. Like /api/armory it
        reads saved gear, not overseer_snapshot, so it is not subject to the
        60s freshness rule and answers for someone offline. Every score is
        gearscore's; gearupgrades only lays the slots out. The payload is
        upgrades_payload's, which /api/v2/upgrades extends. A failed read is
        _answer's 503.
        """
        return upgrades_payload(query.get("name", [""])[0])

    # --- the virtual game client (vclient.py) ---------------------------
    # Below _armory_member for the same reason it sits here: several suites
    # slice this class between two handlers and assert that no request
    # parameter is read inside the slice. Every one of these takes a name,
    # and the name is only ever compared against the family rosters.
    def _client_scope(self, query: dict):
        """(name, family key, family names) for a roster name, else None."""
        wanted = query.get("name", [""])[0]
        if not _NAME_RE.fullmatch(wanted):
            return None
        for key, names in FAMILIES.families().items():
            if wanted in names:
                return wanted, key, names
        # A MEMBER OF A FAMILY GUILD gets the same frames, as a family of one
        # with no family key: the Lineup tab's gear table opens them. Still a
        # closed set: FAMILIES.may_answer, the guilds the families are in.
        if FAMILIES.may_answer(wanted):
            return wanted, "", [wanted]
        return None

    def _client_frame(self, query: dict, build, what: str) -> None:
        """Scope the name, build the frame, and send it; 404 off the roster."""
        try:
            scope = self._client_scope(query)
            if scope is None:
                self._send(404, "application/json", b'{"error": "not a family member"}')
                return
            payload = build(*scope)
            payload.setdefault("name", scope[0])
            payload["family_key"] = scope[1]
            self._send(200, "application/json", json.dumps(payload).encode())
        except (pymysql.err.MySQLError, OSError):
            # The world, or the way to it, is down: the frame says so.
            log.exception("client %s query failed", what)
            self._send(503, "application/json", b'{"error": "world unreachable"}')
        except Exception:
            # A bug in building the frame is not an outage and is not called one.
            log.exception("client %s frame failed to build", what)
            self._send(500, "application/json", b'{"error": "frame failed to build"}')

    def _client_bags(self, query: dict) -> None:
        """GET /api/client/bags?name=X - the backpack and the four bags, each
        stack the bank policy files carrying where it goes and why (#320)."""
        def build(name, _key, names):
            f = _fetch_client_inventory(name)
            rows = _with_bank_reasons(f["rows"], _fetch_bank_policy(names))
            return vclient.build_inventory(rows, CLIENT_ICONS, vclient.BAGS,
                                           money=f["money"])
        self._client_frame(query, build, "bags")

    def _client_bank(self, query: dict) -> None:
        """GET /api/client/bank?name=X - the bank and its seven bag slots, a
        kept set saying why it is kept (#320)."""
        def build(name, _key, names):
            f = _fetch_client_inventory(name)
            rows = _with_bank_reasons(f["rows"], _fetch_bank_policy(names))
            return vclient.build_inventory(rows, CLIENT_ICONS, vclient.BANK)
        self._client_frame(query, build, "bank")

    def _client_guild_bank(self, query: dict) -> None:
        """GET /api/client/guildbank?name=X - the guild bank, tab by tab."""
        def build(name, _key, _names):
            return vclient.build_guild_bank(**_fetch_client_guild_bank(name),
                                            icons=CLIENT_ICONS)
        self._client_frame(query, build, "guild bank")

    def _client_quests(self, query: dict) -> None:
        """GET /api/client/quests?name=X - one character's quest log, for the
        frame. By name rather than by family key, so a guildmate opened from
        the Lineup tab has one too; the name is scoped like every frame's."""
        def build(name, _key, _names):
            log_ = questlog.build_questlog(**_fetch_questlog([name]), roster=[name])
            member = next((m for m in log_.get("members") or ()
                           if m.get("name") == name), None)
            return {"member": member}
        self._client_frame(query, build, "quests")

    @_get_route("guild runs query failed", default=str)
    def _guild_runs(_query: dict, ctx) -> tuple[int, dict]:
        """GET /api/guildruns - the guild coordinator's groups (guildrun).

        The groups in flight, the last thirty that ended with their outcomes,
        and each (dungeon, band, composition) record the coordinator learns
        from; `resting`, the doors a guild is not asking for now because it
        keeps losing there, with the runs that decided it and when the rest
        ends. No parameters: it is one realm's guild runs. A world without the
        table (the bridge creates it) answers empty rather than 503; any other
        failed read is _answer's 503.
        """
        rd = ctx.read
        payload = guildrun.page(guildrun.recent(rd, n=GUILD_RUNS_LIMIT))
        # Why each run that came back went the way it did.
        guildrun.with_stories(rd, payload["recent"])
        payload["resting"] = guildrun.resting_doors(rd)
        return 200, payload

    @_get_route("guild seats query failed", default=str)
    def _guild_seats(_query: dict, ctx) -> tuple[int, dict]:
        """GET /api/guildseats - the carry-ready tanks and healers per door (#784).

        The bridge counts them every few minutes and leaves one memo row per
        guild (seatmeter.bench); this reads those rows. A guild the bridge has
        not written lately is absent, a world without the memo table answers
        empty rather than 503; any other failed read is _answer's 503.
        """
        rows = ctx.read.rows(seatmeter.BENCH_READ_SQL, (seatmeter.BENCH_KIND,),
                             what="overseer_bridge_memo")
        return 200, seatmeter.page(rows)

    @_get_route("guild chat query failed", default=str)
    def _guild_chat(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/guildchat?guild=X&limit=N - the guild's asks and answers.

        `guild` must be one of the configured guilds (guildrun.limits), else
        400; absent, it is the first one. `limit` is clamped to 1..100 and
        defaults to 30. Newest ask first, each with its answers and, for an
        ask that became a run, that run's outcome. A world without the ask
        tables answers an empty list with `ready: false`, not a 503; any other
        failed read is _answer's 503.
        """
        guilds = guildrun.limits().guilds
        wanted = query.get("guild", [""])[0] or guilds[0]
        if wanted not in guilds:
            return 400, {"error": "not a guild"}
        limit = _guildchat_limit(query.get("limit", [""])[0])
        try:
            payload = _fetch_guild_chat(wanted, limit)
            payload["guilds"] = list(guilds)
        except realmread.Gap as gap:
            if gap.code != realmread.MISSING_TABLE:
                raise
            payload = {"guild": wanted, "guilds": list(guilds),
                       "ready": False, "asks": []}
        return 200, payload

    @_get_route("director state query failed")
    def _director_state(_query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/director - what the Watcher has been told, and what it is doing.

        Read-only and open like every other GET here. Only the order (POST) is
        gated: see _director_post. `overseer_watch` is the bridge's table
        (bridge._ensure_watch_store, #740): one the bridge has not created
        yet holds no order, and the site does not create it.
        """
        # A failed read answers 503 (_answer).
        row = _read_watch_order()
        active = director.mandate_active(row)
        state = director.spectate_state(row, _read_watch_state())
        return 200, {
            "watcher": director.WATCHER_NAME,
            "enabled": bool(_DIRECTOR_TOKEN),
            "active": active,
            "spec": row["spec"] if active else "",
            # The order's target is intent; `watch` below is the confirmed
            # viewpoint the camera actually holds.
            "target": row["target"] if active else "",
            "note": row["note"] if row else "",
            "expires_in": int(row["ttl"]) if active else 0,
            "state": state["state"],
            "arrived": state["arrived"],
            "reason": state["reason"],
            "watch": state["watch"],
            "usage": director.USAGE,
        }

    def _director_post(self) -> None:
        """POST /api/director {"watch": "<order>"} - point the Watcher.

        OPERATOR ONLY, and closed by default: the order is taken only when the
        deployment set OVERSEER_DIRECTOR_TOKEN and the request carries the same
        value in X-Director-Token (compared in constant time). With no token
        configured the door answers 503, never an open endpoint. The body is
        parsed by director.parse_watch, so no name or text from the request
        reaches SQL except as a bound, grammar-checked value. The bridge owns
        `overseer_watch` (#740): before it has created the table, the order
        fails and the door answers 503.
        """
        if not _DIRECTOR_TOKEN:
            self._send(503, "application/json", b'{"error": "the director is not enabled here"}')
            return
        sent = self.headers.get("X-Director-Token") or ""
        if not hmac.compare_digest(sent.encode(), _DIRECTOR_TOKEN.encode()):
            self._send(403, "application/json", b'{"error": "operator only"}')
            return
        request = self._read_json_body()
        if request is None:
            return
        text = request.get("watch") if isinstance(request.get("watch"), str) else ""
        spec = director.parse_watch(text)
        if isinstance(spec, director.SpecError):
            self._send(400, "application/json", json.dumps({"error": spec.why}).encode())
            return
        try:
            with _connect() as conn, conn.cursor() as cur:
                if spec.kind == "off":
                    cur.execute(director.CLEAR_SQL)
                else:
                    cur.execute(director.SET_SQL,
                                (spec.text(), "web:director", director.MANDATE_TTL))
            self._send(200, "application/json", json.dumps(
                {"ok": True, "spec": spec.text(), "expires_in": director.MANDATE_TTL}).encode())
        except Exception:
            log.exception("director order failed")
            self._send(503, "application/json", b'{"error": "world unreachable"}')

    @_get_route("spectate state query failed")
    def _spectate_state(_query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/spectate - where the observer camera is, for the Watch buttons.

        Open like every GET here. `run` is the guild run the camera was told to
        follow (None for any other order), `switch_in` the seconds before a
        different group may take it, and `stream` the observer's broadcast
        address, which is empty until the observer character is in the world.
        """
        state = _spectate_card(_read_watch_order())
        state["watcher"] = director.WATCHER_NAME
        state["stream"] = family.broadcast_url(director.WATCHER_NAME) or ""
        recovery = director.recovery_summary(_read_watcher_stream(), time.time())
        if recovery is not None:
            state["recovery"] = recovery
        return 200, state

    def _spectate_post(self) -> None:
        """POST /api/spectate - point the camera, stop it, or recover its encoder.

        The body carries exactly one of {"run": <id>}, {"character": "<name>"},
        {"stop": true} or {"recover": true}. Behind the operator switch
        (OPERATOR_ROUTES), not a token: no secret reaches a browser. Each is
        turned into an order by director (an integer, a name read through
        parse_watch's grammar, or `off`), so no free text from the request
        reaches SQL except as that bound, checked value. A different target, or
        a stop, inside the dwell is a 409 with the wait. Read-then-write, not a
        transaction: two clicks in the same instant both pass, and the later
        write wins, which is the same outcome the dwell gives a click one
        second later.
        """
        request = self._read_json_body()
        if request is None:
            return
        given = [k for k in ("run", "character", "stop", "recover") if k in request]
        if len(given) != 1:
            self._send(400, "application/json", json.dumps(
                {"error": "send exactly one of run, character, stop or recover"}).encode())
            return
        if given[0] == "recover":
            if request.get("recover") is not True:
                self._send(400, "application/json", json.dumps(
                    {"error": "recover must be true"}).encode())
                return
            try:
                with _SPECTATE_RECOVER_LOCK:
                    with _mysql_lock(
                        _SPECTATE_RECOVER_DB_LOCK, _DB_LOCK_TIMEOUT_SECONDS
                    ):
                        row = _watcher_stream_row(_fetch_streams())
                        verdict = director.recovery_verdict(row, time.time())
                        if verdict.queue:
                            _request_stream(director.WATCHER_NAME, stream.CAM)
                self._send(200, "application/json", json.dumps({
                    "ok": True,
                    "recovering": True,
                    "queued": verdict.queue,
                    "retry_in": verdict.retry_in,
                    "estimate_seconds": verdict.estimate_seconds,
                }).encode())
            except LockNotAcquiredError:
                log.warning(
                    "spectate recovery refused: lock %r busy",
                    _SPECTATE_RECOVER_DB_LOCK,
                )
                self._send(
                    503, "application/json", b'{"error": "recovery busy, retry"}'
                )
            except Exception:
                log.exception("spectate recovery failed")
                self._send(503, "application/json", b'{"error": "world unreachable"}')
            return
        if given[0] == "run":
            spec = director.spectate_spec(request.get("run"))
        elif given[0] == "character":
            spec = director.spectate_character(request.get("character"))
        elif request.get("stop") is True:
            spec = director.spectate_stop()
        else:
            spec = director.SpecError("stop must be true")
        if isinstance(spec, director.SpecError):
            self._send(400, "application/json", json.dumps({"error": spec.why}).encode())
            return
        try:
            current = _read_watch_order()
            verdict = director.spectate_verdict(current, spec.text())
            if not verdict.allowed:
                self._send(409, "application/json", json.dumps(
                    {"error": verdict.reason, "switch_in": verdict.switch_in}).encode())
                return
            if spec.kind == "off":
                if director.mandate_active(current):
                    with _connect() as conn, conn.cursor() as cur:
                        cur.execute(director.CLEAR_SQL)
                self._send(200, "application/json", json.dumps(
                    {"ok": True, "stopped": True, "spec": "off"}).encode())
                return
            with _connect() as conn, conn.cursor() as cur:
                cur.execute(director.SET_SQL,
                            (spec.text(), "web:spectate", director.MANDATE_TTL))
            answer = {
                "ok": True, "spec": spec.text(),
                "expires_in": director.MANDATE_TTL,
                "stream": family.broadcast_url(director.WATCHER_NAME) or "",
            }
            if spec.kind == "run":
                answer["run"] = int(spec.arg)
            else:
                answer["character"] = spec.arg
            self._send(200, "application/json", json.dumps(answer).encode())
        except Exception:
            log.exception("spectate order failed")
            self._send(503, "application/json", b'{"error": "world unreachable"}')

    @_get_route("live groups query failed", default=str)
    def _live_now(_query: dict, ctx) -> tuple[int, director.LiveNow]:
        """GET /api/live - every active dungeon run, raid and battleground.

        Read-only. Dungeons are the guild coordinator's runs that are inside;
        raids and battlegrounds are groups of two or more in the fresh
        overseer_snapshot on those maps (the same 60 second freshness the
        bridge uses). Each group carries the order that jumps the Watcher in,
        which the page posts to /api/spectate. A world without the tables
        answers empty lists.
        """
        rd = ctx.read
        spots = [director.spot_from_row(r) for r in rd.rows(
            "SELECT name, map_id, instance_id, pos_x, pos_y, pos_z, in_combat, "
            "group_leader FROM overseer_snapshot "
            "WHERE updated_at > NOW() - INTERVAL 60 SECOND",
            what="live snapshot")]
        runs = guildrun.active_runs(rd)
        seats = [(r["name"], r["role"]) for r in rd.rows(
            "SELECT name, role FROM overseer_raid_seat", what="live raid seats")]
        return 200, director.live_now(spots, runs, seats, places.map_name)

    def _read_json_body(self) -> dict | None:
        """The POST body as a dict, or None after sending the error itself."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length <= 0:
            self._send(400, "application/json", b'{"error": "empty request"}')
            return None
        if length > MAX_BODY:
            # Bounded read: this endpoint takes a name and a sentence, and
            # an unbounded rfile.read is a memory hole on a public port.
            self._send(413, "application/json", b'{"error": "too much to say"}')
            return None
        ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0]
        if ctype.strip().lower() != "application/json":
            # A page on another origin can POST through the operator's own
            # browser without a preflight only as a simple type (text/plain,
            # a form). Refusing everything but JSON closes that door; the
            # app (app/api.js) and the seer (vision.py) already send it.
            self._send(415, "application/json", b'{"error": "send application/json"}')
            return None
        raw = self._read_body_within_deadline(length)
        if raw is None:
            self._send(408, "application/json", b'{"error": "body not received in time"}')
            return None
        if len(raw) < length:
            self._send(400, "application/json", b'{"error": "body shorter than Content-Length"}')
            return None
        try:
            body = json.loads(raw)
        except ValueError:
            self._send(400, "application/json", b'{"error": "not json"}')
            return None
        if not isinstance(body, dict):
            self._send(400, "application/json", b'{"error": "not json"}')
            return None
        return body

    def _read_body_within_deadline(self, length: int) -> bytes | None:
        """Read up to `length` body bytes within `self.timeout` seconds total, or None.

        The deadline starts when the body read starts, so a client that
        trickles one byte at a time cannot hold a server thread past it. A peer
        that closes early returns the short bytes so the caller can answer 400.
        """
        if length <= 0:
            return b""
        deadline = time.monotonic() + self.timeout
        settimeout = getattr(getattr(self, "connection", None), "settimeout", None)
        pull = getattr(self.rfile, "read1", self.rfile.read)
        chunks = []
        remaining = length
        try:
            while remaining > 0:
                left = deadline - time.monotonic()
                if left <= 0:
                    return None
                if settimeout is not None:
                    settimeout(left)
                chunk = pull(min(remaining, 65536))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
        except TimeoutError:
            return None
        finally:
            if settimeout is not None:
                settimeout(self.timeout)
        return b"".join(chunks)

    def _send_file(self, name: str, ctype: str, transform=None, path: str = "",
                   cache_control: str = "no-store", *,
                   revalidate: bool = True,
                   extra_headers: tuple[tuple[str, str], ...] = ()) -> None:
        # A file missing from the image must be a readable 500, not a bare
        # connection reset - the page keys its error banner off r.ok.
        #
        # A REFUSED TRANSFORM IS THE SAME CLASS OF FAILURE AND GETS THE
        # SAME TREATMENT. basepath.apply raises when the page has lost the
        # placeholder that tells it where it is mounted, and the whole
        # point of that raise is that serving the page anyway would look
        # perfectly normal while addressing the realm at the root. So it
        # has to reach the browser as an error rather than as a page.
        try:
            # `path` is a caller-checked real path (see _app_file); every
            # other caller names a fixed file of the image.
            with open(path or os.path.join(HERE, name), "rb") as f:
                body = f.read()
            if transform is not None:
                body = transform(body)
        except (OSError, ValueError):
            log.exception("static file %s cannot be served", name)
            self._send(500, "text/plain", b"static file missing from image")
            return
        kw = {"extra_headers": extra_headers} if extra_headers else {}
        if revalidate:
            self._send(200, ctype, body, cache_control, **kw)
        else:
            self._send(200, ctype, body, cache_control, revalidate=False, **kw)

    def _etag_for_get(self, code: int, ctype: str, body: bytes,
                      cache_control: str, revalidate: bool,
                      will_gz: bool) -> tuple[str, bytes | None, str]:
        if not (revalidate and code == 200 and "immutable" not in cache_control
                and getattr(self, "command", "") == "GET"):
            return "", None, cache_control
        if cache_control == "no-store":
            cache_control = "no-cache"
        if ctype.split(";")[0].strip() == _GZIP_JSON:
            digest, weak_tag = _json_semantic_digest(body)
        else:
            digest, weak_tag = hashlib.sha256(body).digest(), False
        return _etag_from_digest(digest, weak=weak_tag, gz=will_gz), digest, cache_control

    def _send(self, code: int, ctype: str, body: bytes,
              cache_control: str = "no-store", *,
              revalidate: bool = True,
              extra_headers: tuple[tuple[str, str], ...] = ()) -> None:
        # A successful GET is revalidated rather than refetched: it carries
        # an ETag of its bytes and `no-cache`, so the app's poll of an
        # unchanged answer costs a 304 and no body. The model-viewer files
        # are the one immutable thing here and say so themselves; POSTs,
        # errors and a caller passing revalidate=False keep no-store.
        #
        # A JSON body over GZIP_MIN_BYTES goes out gzipped when the caller
        # accepts it (#2051). Compression lives here because the proxy in
        # front of the pod is configured outside this repo, and a cold load
        # was measured at several MB of plain JSON. The gzipped form gets a
        # "-gz" tag, so the two representations never share a validator.
        will_gz = _will_gzip(self, ctype, body)
        tag, digest, cache_control = self._etag_for_get(
            code, ctype, body, cache_control, revalidate, will_gz
        )
        if tag:
            asked = self.headers.get("If-None-Match", "") if getattr(self, "headers", None) else ""
            if _etag_matches(asked, tag):
                self.send_response(304)
                self.send_header("ETag", tag)
                self.send_header("Cache-Control", cache_control)
                self.send_header("Vary", "Accept-Encoding")
                for hkey, hval in extra_headers:
                    self.send_header(hkey, hval)
                self.end_headers()
                return
        packed = _gzipped(self, ctype, body, digest=digest) if will_gz else None
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        if packed is not None:
            body = packed
            self.send_header("Content-Encoding", "gzip")
        if _compressible(ctype):
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        if tag:
            self.send_header("ETag", tag)
        for hkey, hval in extra_headers:
            self.send_header(hkey, hval)
        self.end_headers()
        self.wfile.write(body)

    def setup(self) -> None:
        super().setup()
        self.rfile = _CountingReader(self.rfile)
        self._body_mark = None

    def parse_request(self) -> bool:
        # The mark is where this request's body starts, set only once its
        # headers parsed. An error response before that point has no body to
        # account for, and the stdlib closes the connection itself.
        self._body_mark = None
        ok = super().parse_request()
        if not ok:
            return False
        # A body whose length cannot be known is refused before routing.
        # int() takes "-5", " 5", "+5" and "5_0", and a front proxy may read
        # any of those differently, so only plain ASCII digits count as a
        # length. Two Content-Length headers, or one beside
        # Transfer-Encoding, are the classic smuggling shapes. send_error
        # sends Connection: close, so whatever bytes follow are dropped.
        lengths = self.headers.get_all("Content-Length") or []
        if len(lengths) > 1 or (lengths and (
                not _CONTENT_LENGTH_RE.fullmatch(lengths[0])
                or self.headers.get("Transfer-Encoding") is not None)):
            self.send_error(400, "Bad Content-Length")
            return False
        self._body_mark = self.rfile.count
        return True

    def _body_unread(self) -> bool:
        """True when the request declared a body not yet read in full.

        Only Content-Length bodies are ever read here, so a chunked body
        (any Transfer-Encoding) always counts as unread.
        """
        mark = getattr(self, "_body_mark", None)
        headers = getattr(self, "headers", None)
        if mark is None or headers is None:
            return False
        if headers.get("Transfer-Encoding") is not None:
            return True
        raw = headers.get("Content-Length")
        if raw is None:
            return False
        # parse_request already refused anything else; fail closed anyway.
        if not _CONTENT_LENGTH_RE.fullmatch(raw):
            return True
        length = int(raw)
        return length != 0 and self.rfile.count - mark < length

    def end_headers(self) -> None:
        # Every response, however it was built, says not to leak the page's
        # address and not to be indexed (basepath.PRIVACY_HEADERS), and carries
        # the baseline browser security headers (basepath.SECURITY_HEADERS):
        # the one place all of them pass through, so a new response cannot forget.
        for name, value in (*basepath.PRIVACY_HEADERS, *basepath.SECURITY_HEADERS):
            self.send_header(name, value)
        # The same one place closes a kept-alive connection whose request
        # body is still (partly) on the socket. send_header sets
        # close_connection when it sees this header.
        if self._body_unread() and not getattr(self, "close_connection", False):
            self.send_header("Connection", "close")
        super().end_headers()

    def log_message(self, fmt, *args):
        log.info("%s " + fmt, self.address_string(), *args)

    # The tables sit at the foot of the class so every method they name is
    # already defined. Values are plain functions, called with the handler
    # instance - a new endpoint is one row, and an unknown path is one miss.
    @_get_route("item query failed")
    def _item(query: dict, _ctx) -> tuple[int, dict]:
        """GET /api/item?entry=N - one item, with where it comes from.

        `entry` must be a positive integer (400 otherwise) and the world must
        know it (404 otherwise). Item data is static, so answers are cached in
        process. The same refusal to take a name as /api/armory: this answers
        about items and nothing else. A failed read is _answer's 503.
        """
        wanted = query.get("entry", [""])[0]
        if not (wanted.isascii() and wanted.isdigit() and 0 < int(wanted) < 2**31):
            return 400, {"error": "not an item entry"}
        payload = _item_payload(int(wanted))
        if payload is None:
            return 404, {"error": "no such item"}
        return 200, payload

    @_get_route("clip shelf query failed", default=str)
    def _clips(_query: dict, ctx) -> tuple[int, dict]:
        """GET /api/clips - the saved clips, newest first, each naming whose view it shows.

        Only clips in a ready row, each with its kind, character, event time
        and the URL the file is served at, plus `view_owner`, the member whose
        live view the clip shows (the subject unless the ledger detail names
        the leader or a party member). A loot clip also carries its item's
        `entry`, `quality`, `icon` and where it dropped (`context`). A realm
        with no ledger yet answers an empty shelf. A failed read answers 503 (_answer).
        """
        return 200, clip_shelf(ctx)

    def _cutter_refused(self) -> bool:
        """True after answering a cutter call that lacks the cutter token."""
        refusal = clipcutter.check_token(self.headers.get("Authorization"), CUTTER_TOKEN)
        if refusal is None:
            return False
        self._send(refusal[0], "application/json", json.dumps(refusal[1]).encode())
        return True

    def _clips_pending(self, query: dict) -> None:
        if not self._cutter_refused():
            self._clips_pending_read(query)

    @_get_route("pending clips query failed")
    def _clips_pending_read(query: dict, ctx) -> tuple[int, dict]:
        """GET /api/clips/pending?paths=a,b&ages=a:3 - the pending rows on those stream
        paths, oldest first, at most 10, with the database clock.

        The optional ages=a:3,b:41 gives, per path, the age in seconds of the
        newest segment its recorder has written; the eye read's tiles use it as
        that view's frame clock. A bad age refuses the poll and stamps nothing."""
        if not _clips_root():
            return 503, {"error": clipcutter.NO_DIR}
        raw = query.get("paths", [""])[0]
        code, payload = clipcutter.pending(ctx.read, raw)
        if code == 200:
            paths = clipcutter.paths_of(raw)
            ages, refusal = clipcutter.ages_of(query.get("ages", [""])[0], paths)
            if refusal:
                return refusal
            now = time.time()
            with _VIEW_SEEN_LOCK:
                for path in paths:
                    _VIEW_SEEN[path] = now
                    if path in ages:
                        _VIEW_SEGMENT[path] = now - ages[path]
                    else:
                        _VIEW_SEGMENT.pop(path, None)
                while len(_VIEW_SEEN) > MAX_FRAMES:
                    oldest = min(_VIEW_SEEN, key=_VIEW_SEEN.get)
                    del _VIEW_SEEN[oldest]
                    _VIEW_SEGMENT.pop(oldest, None)
        return code, payload

    def _cutter_call(self, call, late: bool = False) -> None:
        """Answer a cutter POST: call(cur, query, root) -> (status, payload).
        With `late`, call gets a connect() to open itself instead of a cursor.
        No clip folder is a 503 with a sentence; a failed write is the same 503
        as every other route's."""
        if self._cutter_refused():
            return
        query = parse_qs(urlsplit(self.path).query)
        root = _clips_root()
        if not root:
            code, payload = 503, {"error": clipcutter.NO_DIR}
        else:
            try:
                if late:
                    code, payload = call(_clip_cursor, query, root)
                else:
                    with _clip_cursor() as cur:
                        code, payload = call(cur, query, root)
            except Exception:
                log.exception("cutter call failed: %s", self.path.split("?", 1)[0])
                code, payload = 503, {"error": "world unreachable"}
        self._send(code, "application/json", json.dumps(payload, default=str).encode())

    def _clips_claim(self) -> None:
        """POST /api/clips/claim?id=N - takes a pending row, which becomes cutting."""
        self._cutter_call(lambda cur, q, _root: clipcutter.claim(
            cur, q.get("id", [""])[0]))

    def _clips_file(self) -> None:
        """POST /api/clips/file?id=N[&note=...] - the MP4 as the request body, for a
        cutting row; saved under a name the server derives, 128 MiB at most.

        Streamed to the clip folder, never read whole."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        self._cutter_call(lambda connect, q, root: clipcutter.upload(
            connect, q.get("id", [""])[0], self.rfile, length, root,
            q.get("note", [""])[0], bound=self.connection.settimeout,
            stream_path=q.get("path", [""])[0]),
            late=True)

    def _clips_result(self) -> None:
        """POST /api/clips/result?id=N&state=no_view|failed&reason=X - a drop, from a
        pending or cutting row, with its reason."""
        self._cutter_call(lambda cur, q, _root: clipcutter.result(
            cur, q.get("id", [""])[0], q.get("state", [""])[0],
            q.get("reason", [""])[0]))

    GET_ROUTES = {
        # First, because it is the question every other row here answers
        # inside of (tracker-996c0da9).
        "/api/realm": _realm,
        "/api/map": _map,
        "/api/family": _family,
        "/api/wall": _wall,
        "/api/auras": _auras,
        "/api/meter": _meter,
        "/api/armory": _armory,
        "/api/armory/member": _armory_member,
        "/api/upgrades": _upgrades,
        "/api/item": _item,
        "/api/client/bags": _client_bags,
        "/api/client/bank": _client_bank,
        "/api/client/guildbank": _client_guild_bank,
        "/api/client/quests": _client_quests,
        "/api/wealth": _wealth,
        "/api/questlog": _questlog,
        "/api/needs": _needs,
        "/api/loot": _loot,
        "/api/clips": _clips,
        "/api/clips/pending": _clips_pending,
        "/api/runtimeline": _run_timeline,
        "/api/raidgoals": _raidgoals,
        "/api/guildgear": _guild_gear,
        "/api/guildprofessions": _guild_professions,
        "/api/guildrouting": _guild_routing,
        "/api/trades": _trades,
        "/api/recap": _recap,
        "/api/council": _council,
        "/api/eye": _eye,
        "/api/agenda": _agenda,
        "/api/levelroute": _levelroute,
        "/api/party-status": _party_status,
        "/api/guildruns": _guild_runs,
        "/api/guildseats": _guild_seats,
        "/api/guildchat": _guild_chat,
        "/api/decree": _decree,
        "/api/thoughts": _thoughts,
        "/api/chat/party": _chat_party,
        "/api/watch": _watch_state,
        "/api/director": _director_state,
        "/api/spectate": _spectate_state,
        "/api/live": _live_now,
        "/": _index,
        "/index.html": _index,
        "/shapes.json": _shapes_file,
        "/jquery.min.js": _jquery_file,
        "/manifest.webmanifest": _manifest_file,
        "/sw.js": _sw_file,
        "/apple-touch-icon.png": _touch_icon,
        "/icon-192.png": _icon_192,
        "/icon-512.png": _icon_512,
        "/api/frame": _frame_get,
        "/healthz": _healthz,
    }
    POST_ROUTES = {
        "/api/chat": _chat_post,
        "/api/decree": _decree_post,
        "/api/watch": _watch_post,
        "/api/director": _director_post,
        "/api/spectate": _spectate_post,
        "/api/frame": _frame_post,
        "/api/streamclient": _clientstate_post,
        "/api/restart-notice": _restart_notice_post,
        # The cutter routes need the shared CUTTER_TOKEN as a bearer header
        # (_cutter_refused); with it unset they refuse.
        "/api/clips/claim": _clips_claim,
        "/api/clips/file": _clips_file,
        "/api/clips/result": _clips_result,
    }


class ReadOnlyHandler(Handler):
    """The GET half of Handler, served on READONLY_PORT.

    Every method but GET is refused with 405 in parse_request, before any
    do_* method or route table is consulted, so an unknown verb is refused
    the same way POST is. POST_ROUTES is emptied as well: a write route is
    unreachable here even if a later change dispatched to do_POST.
    """

    POST_ROUTES: dict = {}

    def do_GET(self):  # noqa: N802 (stdlib naming)
        # A GET that writes never runs here. The kept answer is served when
        # the route cache holds one; otherwise the port answers 503.
        path = self.path.split("?", 1)[0]
        meta = ROUTE_META.get(path)
        if meta is not None and meta.writes_probe:
            query = parse_qs(urlsplit(self.path).query)
            kept = SHARED_READS.peek(_shared_key(path, query))
            if kept is not None:
                self._send(*kept)
                return
            self._send(503, "application/json",
                       b'{"error": "this read is served by the main port only"}')
            return
        super().do_GET()

    def parse_request(self) -> bool:
        if not super().parse_request():
            return False
        if self.command == "GET":
            return True
        # The connection closes after a refusal: a request body may still be
        # on the socket, and a HEAD client does not read the response body,
        # so either leftover would otherwise be parsed as the next message.
        self._send(405, "text/plain", b"read-only port: GET only",
                   extra_headers=(("Allow", "GET"), ("Connection", "close")))
        return False


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

    # AFTER basicConfig on purpose: this is the one startup step that is
    # allowed to fail, so its exception must actually be formatted and
    # visible rather than emitted through an unconfigured root logger.
    #
    # The stream table must exist before the first watch request, and the
    # migration must run against the LIVE shape rather than be assumed by
    # a CREATE that is a no-op on an existing table. Degrades loudly and
    # keeps serving: a broken stream store must not take the map down,
    # because the map is what the operator actually uses.
    try:
        _ensure_stream_store()
    except Exception:
        log.exception("stream store unavailable - watch controls will fail")

    # Started whatever the store said: a sweep that fails logs and tries
    # again on the next tick.
    start_stream_sweeper()

    # The clip ledger. The scan creates its own table on every tick, so a
    # database that is down now costs a logged failed tick, never a scanner
    # that stays broken until restart; it never stops the map.
    start_clip_scanner()

    # Bound before the main port, so a port clash stops the process at
    # startup rather than leaving the readers with nothing to dial.
    readonly = ThreadingHTTPServer((LISTEN_HOST, READONLY_PORT), ReadOnlyHandler)
    threading.Thread(target=readonly.serve_forever, name="readonly-http",
                     daemon=True).start()
    log.info("serving read-only GETs on :%d", READONLY_PORT)

    server = ThreadingHTTPServer((LISTEN_HOST, PORT), Handler)
    log.info("serving on :%d (threads: %s)", PORT, threading.active_count())
    server.serve_forever()


if __name__ == "__main__":
    main()
