-- ticket: 4011
-- repo: quadseven/wow-overseer
-- 4011 The Fall of Ameth'Aran (quest 953): creatures 17188 and 17189 each have a spawn on the map, so the quest can be finished.
-- Proven: a completed row for quest 953 exists (a quester can finish it, and the stall reason is gone).
-- Disproven: none (the ticket explains the creatures are spawned; the test proves it).
-- No evidence: no completed row yet.
SELECT '4011' AS ticket,
       CASE WHEN t.completed > 0 THEN 'proven' ELSE 'no_evidence' END AS verdict,
       CONCAT('completed_rows=', t.completed) AS evidence
FROM (
  SELECT (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
          WHERE quest = 953 AND state = 'completed') AS completed
) t;
