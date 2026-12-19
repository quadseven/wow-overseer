-- ticket: 3147
-- repo: quadseven/wow-overseer
-- 3147 Quest 368 is broken: A New Plague.
-- Proven: a completed row for quest 368 exists (a quester can finish it).
-- Disproven: no completed row exists.
SELECT '3147' AS ticket,
       CASE
         WHEN t.completed > 0 THEN 'proven'
         ELSE 'no_evidence'
       END AS verdict,
       CONCAT('completed_rows=', t.completed) AS evidence
FROM (
  SELECT
    (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
     WHERE quest = 368 AND state = 'completed') AS completed
) t;
