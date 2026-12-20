-- ticket: 4396
-- repo: quadseven/wow-overseer
-- Plagued Lands (quest 2118): check for Captured Rabid Thistle Bear spawns.
-- Disproven: a quester completed the quest or creature 11836 has a spawn.
-- Proven: the world has spawn data but none for 11836, with no completion.
-- No evidence: the spawn table is empty and there is no completion.
SELECT '4396' AS ticket,
       CASE WHEN t.completed > 0 OR t.spawns > 0 THEN 'disproven'
            WHEN t.has_world_data = 1 AND t.spawns = 0 THEN 'proven'
            ELSE 'no_evidence' END AS verdict,
       CONCAT('completed_rows=', t.completed, ' creature_11836_spawns=', t.spawns,
              ' has_world_data=', t.has_world_data) AS evidence
FROM (SELECT
        (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
          WHERE quest = 2118 AND state = 'completed') AS completed,
        (SELECT COUNT(*) FROM acore_world.creature WHERE id = 11836) AS spawns,
        EXISTS (SELECT 1 FROM acore_world.creature) AS has_world_data) t;
