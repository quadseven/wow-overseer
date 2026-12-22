"""#4468: no mage sails for a spell that is taught on map 530 alone."""

from fixproof import Probe, at_most
from fixprobes._sql import rows

# The level 60 mages the training pass has walked that know every mage spell a
# trainer on map 0 or 1 teaches their side, so what they still wait for is taught
# on map 530 alone. No other class has such a spell up to level 60
# (tests/test_classtrain_reach.py).
_SPENT_MAGES = (
    "FROM characters c WHERE c.class = 8 AND c.level = 60 "
    "AND EXISTS (SELECT 1 FROM overseer_command p WHERE p.source = "
    "CONCAT('guildtrain:', c.name) COLLATE utf8mb4_0900_ai_ci) "
    "AND NOT EXISTS (SELECT 1 FROM acore_world.trainer t "
    "JOIN acore_world.trainer_spell ts ON ts.TrainerId = t.Id "
    "WHERE t.Type = 0 AND t.Requirement = 8 AND ts.ReqLevel <= 60 "
    "AND NOT EXISTS (SELECT 1 FROM character_spell k "
    "WHERE k.guid = c.guid AND k.spell = ts.SpellId) "
    "AND (ts.ReqAbility1 = 0 OR EXISTS (SELECT 1 FROM character_spell k "
    "WHERE k.guid = c.guid AND k.spell = ts.ReqAbility1)) "
    "AND EXISTS (SELECT 1 FROM acore_world.creature_default_trainer d "
    "JOIN acore_world.creature s ON s.id = d.CreatureId "
    "JOIN acore_world.creature_template n ON n.entry = s.id "
    "JOIN acore_world.factiontemplate_dbc f ON f.ID = n.faction "
    "WHERE d.TrainerId = t.Id AND s.map IN (0, 1) AND (f.EnemyGroup & "
    "CASE WHEN c.race IN (1, 3, 4, 7, 11) THEN 2 ELSE 4 END) = 0))"
)
# A trainer walk of the row's member, later than the row, that bought a spell.
_LEARNED_LATER = (
    "EXISTS (SELECT 1 FROM overseer_command w "
    "WHERE w.source = CONCAT('guildtrain:', o.target_name) "
    "AND w.id > o.id AND w.status = 'applied' "
    'AND w.result LIKE \'%"outcome":"learned"%\')'
)

PROBE = Probe(
    pr=4468,
    ticket=4463,
    what="trainer crossings asked for a mage no trainer over there can teach",
    covers="what counts as a waiting spell (classtrain.reachable), read by the "
    "crossing it plans. A crossing whose member learned something at a trainer "
    "afterwards is left out: the reads know only what it knows now. The trainer "
    "walk, the hearth and the savings follow the same count and are not read "
    "here, nor is whether the other members still learn",
    chances="SELECT c.guid AS id, c.name AS member, NOW() AS at " + _SPENT_MAGES,
    effects=rows(
        "train-cross",
        "AND o.target_name IN (SELECT c.name COLLATE utf8mb4_0900_ai_ci "
        + _SPENT_MAGES
        + ") AND NOT "
        + _LEARNED_LATER,
    ),
    expect=at_most(0),
    hours=24,
    before_chances=9,
    before=116,
)
