-- ticket: 4079
-- repo: quadseven/wow-overseer
-- 4079 Deep Ocean, Vast Sea (quest 982): items 12191 and 12192 are looted from
-- spawned gameobjects 175165 and 175166, so the quest can be finished.
-- Proven: a completed row for quest 982 exists (a quester can finish it, and the stall reason is gone).
-- Disproven: none (the ticket explains the items are sourced; the test proves it).
-- No evidence: no completed row yet.
SELECT '4079' AS ticket,
       CASE WHEN t.completed > 0 THEN 'proven' ELSE 'no_evidence' END AS verdict,
       CONCAT('completed_rows=', t.completed) AS evidence
FROM (
  SELECT (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
          WHERE quest = 982 AND state = 'completed') AS completed
) t;
