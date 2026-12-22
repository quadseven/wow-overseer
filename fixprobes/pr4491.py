"""#4491: a class walk that found no ground is not asked again on the spot."""

from fixproof import Probe, at_most
from fixprobes._sql import refused_again, refused_walks

_BAD_GROUND = "the ground toward the trainer does not hold"

PROBE = Probe(
    pr=4491,
    ticket=4486,
    what="class walks that found no ground again where they found none inside a day",
    covers="who the training pass asks (classtrain.bad_ground_here). The bridge "
    "holds a spot of 50 yards and this reads 25, because a member can move between "
    "the plan and the answer. A chance is a class walk that found no ground. Whether "
    "the member gets to its trainer another way is not read here",
    chances=refused_walks(_BAD_GROUND),
    effects=refused_again(_BAD_GROUND),
    expect=at_most(0),
    hours=168,
    before_chances=57,
    before=49,
)
