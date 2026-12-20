-- ticket: 4396
-- repo: quadseven/wow-overseer
-- 4396 Plagued Lands (quest 2118, Darkshore, level 14): creature 11836
-- (Captured Rabid Thistle Bear) has 0 spawns, so the kill objective is
-- unsourced and the quest stalls.
-- Proven: no completed row for quest 2118 (the 0-spawn reading holds; the
-- kill is unmet and the quest cannot be finished).
-- Disproven: a completed row for quest 2118 exists (a quester finished it,
-- so the creature does spawn on the live realm and the ticket's premise is
-- wrong).
-- No evidence: no completed row yet.
SELECT '4396' AS ticket,
       CASE WHEN t.completed > 0 THEN 'disproven' ELSE 'proven' END AS verdict,
       CONCAT('completed_rows=', t.completed) AS evidence
FROM (
  SELECT (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
          WHERE quest = 2118 AND state = 'completed') AS completed
) t;
