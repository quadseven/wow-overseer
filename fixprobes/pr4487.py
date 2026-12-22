"""#4487: a class walk refused for want of a way is not asked again on the spot."""

from fixproof import Probe, at_most
from fixprobes._sql import refused_again, refused_walks

# The module's two sentences for a class walk with no trainer it can reach begin
# with this.
_NO_TRAINER = "no trainer of this character''s class "

PROBE = Probe(
    pr=4487,
    ticket=4483,
    what="class walks refused again where the member was refused inside a day",
    covers="who the training pass asks (classtrain.refused_here). The bridge holds "
    "a spot of 50 yards and this reads 25, because a member can move between the "
    "plan and the answer. A chance is a class walk refused for having no trainer it "
    "can reach. The refusal for the water around Teldrassil is not read here, nor is "
    "whether anybody learns",
    chances=refused_walks(_NO_TRAINER),
    effects=refused_again(_NO_TRAINER),
    expect=at_most(0),
    hours=24,
    before_chances=96,
    before=69,
)
