"""What a head's own screen shows, read by a small local vision model.

WHY THIS EXISTS. Jev reads text only: TypeSafe's docs say state is a string,
a JSON object or an array of text values, with no image input, and that
anything else is to be turned into text or structured fields first. The two
family heads have real game clients, and a frame of one shows things no table
holds: a loading screen, a dialog left open, a character facing a wall, a
ghost walking back. So a frame is turned into a handful of typed fields here,
and those fields ride in the Jev state beside the movement facts
(`situation.Situation.vision`).

WHERE THE FRAME COMES FROM. The map server already keeps the last JPEG each
character's capture agent posted (`/api/frame`, frames.py). This module reads
it from there and never captures anything itself. No frame, or a stale one,
is a status and no fields, never a guess.

WHO READS IT. A vision model behind the operator's model gateway, on the
OpenAI chat completions path the bridge already uses: the frame rides as an
`image_url` data URI and `response_format` carries a JSON schema, so the
answer is typed. Ollama's `/api/chat` was the path once; the gateway's
engines no longer speak it, and a model only Ollama held answered nothing
but 503s (infra#9060). The schema's first
field is a free sentence (`seen`): measured on the dev world's frames, a
schema of bare enums answered "dungeon_interior" for a snowy outpost and a
desert canyon alike, and letting the model say what it sees first fixed that.

BOUNDED THE WAY jev.Client IS. One look per head per LOOK_SECONDS at most,
answered from the last look in between; one hard deadline; no retry. A slow
or absent model costs the question its `leader_screen` field and nothing else.

FAILS CLOSED. A model call the gateway answers with an error will not fix
itself in a minute, so it stops looks for MODEL_BACKOFF_SECONDS and one
warning names the status and the gateway's reason. Asking again each minute
only fills the gateway's error rate, which its canary gate reads. Only a
status that says the MODEL is gone (MODEL_GONE: no target for it, or a model
the engine does not hold) stops every head; any other error, such as a 400
or 413 one head's frame caused, stops that head alone, so one bad frame never
blinds the others.

NOT ATTESTATION. frames.py says it: anything on the network can post a frame
under any name. A small model's reading of one frame can also simply be
wrong. The state says so in `source`, and nothing here acts on it.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

import llmpool

log = logging.getLogger("wow-overseer.vision")

FRAME_URL = "http://wow-map:8080/api/frame"
# The gateway's own "whatever is warm" name, as the bridge's LLM_MODEL
# defaults to. VISION_MODEL, else LLM_MODEL, overrides it.
MODEL = "spark:warm-any"
TIMEOUT_SECONDS = 20.0
# At most one look per head this often.
LOOK_SECONDS = 60.0
# After the gateway refuses the model call, no look for this long.
MODEL_BACKOFF_SECONDS = 900.0
# Statuses that mean the model or its target is unavailable to every request:
# the gateway's 503 when no engine serves the model, and an engine's 404 for a
# model it does not hold. Every other error is held against one head only.
MODEL_GONE = frozenset({404, 503})
# A frame older than this is not what the screen shows now.
FRESH_SECONDS = 120

SCREENS = ("in_world", "loading_screen", "login_screen", "disconnected", "blank")
FLAGS = ("dead", "fighting", "swimming", "window_open", "facing_obstacle")
SEEN_CHARS = 160

SCHEMA = {
    "type": "object",
    "properties": dict(
        {
            "seen": {"type": "string"},
            "screen": {"type": "string", "enum": list(SCREENS)},
        },
        **{flag: {"type": "boolean"} for flag in FLAGS},
    ),
    "required": ["seen", "screen", *FLAGS],
}

PROMPT = (
    "One frame of a World of Warcraft (3.3.5a) client, seen from behind the "
    "player's character. Answer as JSON. "
    '"seen": one sentence saying what you see. '
    '"screen": in_world, loading_screen, login_screen, disconnected or blank. '
    '"dead": true if the world is grey (a ghost) or a release-spirit or '
    "resurrect box shows. "
    '"fighting": true if the character or its party is attacking or being '
    "attacked. "
    '"swimming": true if the character is in water. '
    '"window_open": true if a vendor, quest, gossip, bag, map or error window '
    "covers the middle of the screen (the chat box, quest tracker and minimap "
    "do not count). "
    '"facing_obstacle": true if a wall, cliff, tree or rock fills the view '
    "right in front of the character."
)

SOURCE = "a small vision model's reading of one frame; it can be wrong"

# Look.status values. Only SEEN carries fields.
SEEN = "seen"
OFF = "off"
NO_FRAME = "no_frame"
STALE = "stale"
FAILED = "failed"
INVALID = "invalid"
UNAVAILABLE = "model_unavailable"


def enabled(environ=None) -> bool:
    """VISION_MODE=off turns every look off; anything else leaves it on."""
    env = os.environ if environ is None else environ
    return str(env.get("VISION_MODE", "") or "").strip().lower() != "off"


def heads(environ=None) -> frozenset:
    """The characters with a game client, from WOW_STREAMED_CHARACTERS.

    UNSET MEANS NOBODY HERE, unlike the Watch tab's reading (family.py), where
    unset means every character gets a stream URL to try. A look costs a
    model call, and a character with no client has no frame to look at.
    """
    env = os.environ if environ is None else environ
    raw = str(env.get("WOW_STREAMED_CHARACTERS", "") or "")
    return frozenset(n.strip() for n in raw.split(",") if n.strip())


def _ascii(text: str) -> str:
    """Printable ASCII only, one line. A small model can drift into another
    script mid-sentence, and the sentence is only ever a hint."""
    return " ".join("".join(c for c in text if 32 <= ord(c) < 127).split())


def parse(raw) -> dict | None:
    """The model's answer as typed fields, or None. Nothing is taken on trust:
    every key must be present with its type, and the screen one of SCREENS."""
    if isinstance(raw, (bytes, str)):
        try:
            raw = json.loads(raw)
        except (TypeError, ValueError):
            return None
    if not isinstance(raw, dict):
        return None
    screen = raw.get("screen")
    seen = raw.get("seen")
    if screen not in SCREENS or not isinstance(seen, str):
        return None
    out = {"screen": screen}
    for flag in FLAGS:
        value = raw.get(flag)
        if not isinstance(value, bool):
            return None
        out[flag] = value
    out["seen"] = _ascii(seen)[:SEEN_CHARS]
    return out


def answer_text(body: dict) -> str:
    """The answer out of an OpenAI chat completions reply. An engine that
    reasons despite `enable_thinking` false can leave `content` empty and put
    the JSON in `reasoning_content`, so both are read."""
    choices = body.get("choices") if isinstance(body, dict) else None
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0]
    message = first.get("message") if isinstance(first, dict) else None
    if not isinstance(message, dict):
        return ""
    return str(message.get("content") or message.get("reasoning_content") or "")


def refusal(status: int, raw: bytes) -> str:
    """One short line for a gateway error reply: its error type, else the
    status alone. The body is the gateway's, so only a bounded ASCII token of
    it is ever logged."""
    try:
        body = json.loads(raw)
    except (TypeError, ValueError):
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    kind = ""
    if isinstance(error, dict):
        kind = str(error.get("type") or error.get("code") or "")
    elif isinstance(body, dict) and isinstance(body.get("detail"), str):
        kind = body["detail"]
    kind = _ascii(kind)[:80]
    return "HTTP %d%s" % (status, (" " + kind) if kind else "")


def request_body(model: str, jpeg: bytes) -> dict:
    """An OpenAI chat completions request: the prompt and the frame as one
    user turn, the schema as `response_format`, thinking off."""
    image = "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")
    return {
        "model": model,
        "stream": False,
        "temperature": 0,
        "max_tokens": 300,
        "chat_template_kwargs": {"enable_thinking": False},
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "screen", "schema": SCHEMA},
        },
        "messages": [
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": PROMPT},
                    {"type": "image_url", "image_url": {"url": image}},
                ],
            }
        ],
    }


@dataclass(frozen=True)
class Look:
    """One look at one head's screen. `fields` is None unless status is SEEN."""

    name: str
    status: str
    at: float
    fields: dict | None = None
    frame_age: int | None = None
    latency_ms: int = 0
    # Set only when the gateway answered the model call with an error.
    refused: str = ""
    # That error's HTTP status, 0 when there was none.
    refused_status: int = 0

    def state(self, now: float) -> dict | None:
        """What the Jev state carries, or None when nothing was seen."""
        if self.fields is None:
            return None
        age = int(now - self.at) + int(self.frame_age or 0)
        return dict(self.fields, seconds_old=max(0, age), source=SOURCE)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect is answered as the 3xx it is, never followed: the two URLs
    here are the operator's, and a hop to anywhere else is not one of them."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: PLR0913 - the stdlib's signature
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def plain_http(url: str) -> bool:
    """Only http and https are ever opened (no file:, ftp: or custom scheme)."""
    return urllib.parse.urlsplit(str(url or "")).scheme in ("http", "https")


def _http(url: str, body: bytes | None, timeout: float) -> tuple:
    """GET (body None) or POST JSON; (status, bytes). Runs in a thread.

    Only an http(s) URL reaches here (`Seer` turns itself off on any other
    scheme), and a redirect is returned as its status rather than followed.
    """
    if not plain_http(url):
        raise ValueError("refusing a non-http URL")
    headers = {"Content-Type": "application/json"} if body is not None else {}
    request = urllib.request.Request(  # noqa: S310 - scheme checked above
        url, data=body, headers=headers, method="POST" if body is not None else "GET"
    )
    try:
        with _OPENER.open(request, timeout=timeout) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.read() or b""
        finally:
            exc.close()


CHAT_PATH = "/v1/chat/completions"


def vision_url(environ) -> str:
    """VISION_URL, else the bridge's own LLM_URL.

    One gateway, named once: the bridge already talks to the model gateway's
    OpenAI chat completions path, and that path takes images and a JSON
    schema too. Only that path is used; "" (off) when the first URL set is
    any other, or neither is set.
    """
    for key in ("VISION_URL", "LLM_URL"):
        url = str(environ.get(key, "") or "").strip()
        if url:
            return url if url.endswith(CHAT_PATH) else ""
    return ""


def vision_model(environ) -> str:
    """VISION_MODEL, else the bridge's LLM_MODEL, else MODEL."""
    for key in ("VISION_MODEL", "LLM_MODEL"):
        model = str(environ.get(key, "") or "").strip()
        if model:
            return model
    return MODEL


class Seer:
    """Looks at a head's last frame, at most once per LOOK_SECONDS."""

    def __init__(
        self,
        *,
        frame_url: str = FRAME_URL,
        vision_url: str = "",
        model: str = MODEL,
        timeout: float = TIMEOUT_SECONDS,
        every: float = LOOK_SECONDS,
        backoff: float = MODEL_BACKOFF_SECONDS,
        on: bool = True,
        transport=None,
        clock=time.monotonic,
    ):
        self.frame_url = frame_url
        self.vision_url = vision_url
        self.model = model
        self.timeout = max(1.0, float(timeout))
        self.every = float(every)
        self.backoff = float(backoff)
        self.on = bool(on) and bool(vision_url)
        if self.on and not (plain_http(vision_url) and plain_http(frame_url)):
            log.warning("vision: VISION_URL and VISION_FRAME_URL must be http(s); off")
            self.on = False
        if self.on and not vision_url.endswith(CHAT_PATH):
            log.warning("vision: VISION_URL must end in %s; off", CHAT_PATH)
            self.on = False
        # Monotonic time before which no model call is made: for every head
        # after a MODEL_GONE refusal, per head after any other refusal.
        self._down_until = 0.0
        self._head_down_until: dict = {}
        self._transport = transport or _http
        self._clock = clock
        self._last: dict = {}
        self._busy: set = set()

    @classmethod
    def from_env(cls, environ=None, **kw) -> "Seer":
        env = os.environ if environ is None else environ
        return cls(
            frame_url=env.get("VISION_FRAME_URL", FRAME_URL) or FRAME_URL,
            vision_url=vision_url(env),
            model=vision_model(env),
            timeout=float(env.get("VISION_TIMEOUT_SECONDS", TIMEOUT_SECONDS)),
            every=float(env.get("VISION_LOOK_SECONDS", LOOK_SECONDS)),
            on=enabled(env),
            **kw,
        )

    def last(self, name: str) -> Look | None:
        return self._last.get(name)

    async def look(self, name: str) -> Look:
        """The head's screen now, or the last look if it is recent enough."""
        now = self._clock()
        if not self.on:
            return Look(name, OFF, now)
        if now < max(self._down_until, self._head_down_until.get(name, 0.0)):
            return Look(name, UNAVAILABLE, now)
        prior = self._last.get(name)
        if prior is not None and now - prior.at < self.every:
            return prior
        if name in self._busy:
            return prior or Look(name, FAILED, now)
        self._busy.add(name)
        try:
            found = await asyncio.wait_for(
                llmpool.call(self._look_now, name, now), self.timeout + 5.0
            )
        except asyncio.TimeoutError:
            found = Look(name, FAILED, now)
        except Exception as exc:  # the transport's own failure, of any kind
            log.info("vision: %s look failed: %s", name, type(exc).__name__)
            found = Look(name, FAILED, now)
        finally:
            self._busy.discard(name)
        self._last[name] = found
        if found.refused:
            self._refused(found)
        log.info(
            "vision: %s status=%s frame_age=%s latency_ms=%d%s",
            name,
            found.status,
            found.frame_age,
            found.latency_ms,
            (" screen=" + found.fields["screen"]) if found.fields else "",
        )
        return found

    def _refused(self, found: Look) -> None:
        """Hold off after the gateway refused a model call: every head when
        the status says the model is gone, else only the head that asked."""
        until = found.at + self.backoff
        if found.refused_status in MODEL_GONE:
            self._down_until = max(self._down_until, until)
            log.warning(
                "vision: the gateway refused model %s (%s); no look for %ds",
                self.model,
                found.refused,
                int(self.backoff),
            )
            return
        self._head_down_until[found.name] = until
        log.warning(
            "vision: the gateway refused %s's look (%s); no look by %s for %ds",
            found.name,
            found.refused,
            found.name,
            int(self.backoff),
        )

    def _look_now(self, name: str, now: float) -> Look:
        sep = "&" if "?" in self.frame_url else "?"
        status, raw = self._transport(
            "%s%sname=%s&meta=1" % (self.frame_url, sep, urllib.parse.quote(name)),
            None,
            self.timeout,
        )
        if status != 200:
            return Look(name, NO_FRAME, now)
        try:
            meta = json.loads(raw)
        except (TypeError, ValueError):
            return Look(name, NO_FRAME, now)
        age = meta.get("captured_seconds_ago") if isinstance(meta, dict) else None
        if not isinstance(meta, dict) or not meta.get("has_frame") or age is None:
            return Look(name, NO_FRAME, now)
        if int(age) > FRESH_SECONDS:
            return Look(name, STALE, now, frame_age=int(age))
        status, jpeg = self._transport(
            "%s%sname=%s" % (self.frame_url, sep, urllib.parse.quote(name)),
            None,
            self.timeout,
        )
        if status != 200 or not jpeg:
            return Look(name, NO_FRAME, now)
        started = self._clock()
        body = json.dumps(request_body(self.model, jpeg)).encode("utf-8")
        status, raw = self._transport(self.vision_url, body, self.timeout)
        latency = int(round((self._clock() - started) * 1000))
        if status != 200:
            return Look(
                name,
                FAILED,
                now,
                frame_age=int(age),
                latency_ms=latency,
                refused=refusal(status, raw),
                refused_status=int(status),
            )
        try:
            reply = json.loads(raw)
        except (TypeError, ValueError):
            return Look(name, INVALID, now, frame_age=int(age), latency_ms=latency)
        fields = parse(answer_text(reply))
        if fields is None:
            return Look(name, INVALID, now, frame_age=int(age), latency_ms=latency)
        return Look(
            name, SEEN, now, fields=fields, frame_age=int(age), latency_ms=latency
        )
