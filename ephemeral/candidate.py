"""A server build the realm does not run yet, named by a decree for its treatment arm.

`world.image: {candidate: {worldserver: sha256:..., dbimport: sha256:...}}` names the two
digests and nothing else. The registry path is the realm's own, so no other registry can
be named. The commits come from labels the build writes into each image, never from the
decree: a typed commit would only be somebody's word. Two images of two builds are refused.

A candidate shows what a build does before a roll. It is not the realm, so its result
ticks no box and closes no issue (see collect).
"""

import re

from . import imagecommit

IMAGES = ("worldserver", "dbimport")
BUILD_LABEL = "overseer.build"
# image label -> the variable the realm's Deployment gives the same commit
PIN_LABELS = {
    "overseer.pin.core": "OVERSEER_PIN_CORE",
    "overseer.pin.playerbots": "OVERSEER_PIN_PLAYERBOTS",
    "overseer.pin.overseer": "OVERSEER_PIN_OVERSEER",
    "overseer.pin.dungeon-clear": "OVERSEER_PIN_DUNGEON_CLEAR",
}
HEADLINE = "CANDIDATE, NOT THE REALM'S"
_DIGEST = re.compile(r"^sha256:[a-f0-9]{64}$")
_BUILD = re.compile(r"^[a-f0-9]{16}$")


class CandidateError(Exception):
    """The candidate cannot be shown to be one build of known commits."""


def named(world):
    """The candidate a decree's `world` names, or None."""
    image = world.get("image")
    return image.get("candidate") if isinstance(image, dict) else None


def well_formed(image):
    """Is this `world.image` value a candidate of two full digests?"""
    want = image.get("candidate") if isinstance(image, dict) else None
    return (
        isinstance(want, dict)
        and set(image) == {"candidate"}
        and set(want) == set(IMAGES)
        and all(isinstance(d, str) and _DIGEST.match(d) for d in want.values())
        and want["worldserver"] != want["dbimport"]
    )


def _facts(kind, labels):
    """(build number, pins) from one image's labels."""
    build = labels.get(BUILD_LABEL, "")
    pins = {
        var: imagecommit.valid_sha(labels.get(name)) for name, var in PIN_LABELS.items()
    }
    if not _BUILD.match(build) or None in pins.values():
        raise CandidateError(
            f"the candidate's {kind} image does not say which build and commits it is of; "
            "only a build that labels its images can be a candidate"
        )
    return build, pins


def resolve(want, live_images, image_labels):
    """(images, pins, build) of the named candidate, read from the images themselves."""
    images = {k: live_images[k].partition("@")[0] + "@" + want[k] for k in IMAGES}
    if images["worldserver"] == live_images["worldserver"]:
        raise CandidateError(
            "the realm runs this candidate now; set image: follow-dev to play it as the realm's"
        )
    try:
        facts = {k: _facts(k, image_labels(images[k])) for k in IMAGES}
    except imagecommit.RegistryError as exc:
        raise CandidateError(f"a candidate image could not be read: {exc}") from exc
    if facts["worldserver"] != facts["dbimport"]:
        raise CandidateError("the candidate's two images are not of one build")
    build, pins = facts["worldserver"]
    return images, pins, build
