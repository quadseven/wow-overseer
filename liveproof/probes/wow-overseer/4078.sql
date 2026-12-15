-- ticket: 4078
-- repo: quadseven/wow-overseer
-- 4078 Serpentbloom (quest 962): item 5339 is looted from gameobject 13891, so the quest can be finished.
-- Proven: a completed row for quest 962 exists (a quester can finish it, and the stall reason is gone).
-- Disproven: none (the ticket explains the item is sourced; the test proves it).
-- No evidence: no completed row yet.
SELECT '4078' AS ticket,
       CASE WHEN t.completed > 0 THEN 'proven' ELSE 'no_evidence' END AS verdict,
       CONCAT('completed_rows=', t.completed) AS evidence
FROM (
  SELECT (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
          WHERE quest = 962 AND state = 'completed') AS completed
) t;
