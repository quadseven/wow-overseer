-- ticket: 3676
-- repo: quadseven/wow-overseer
-- 3676 Quest 784 is broken: Vanquish the Betrayers.
-- Proven: a completed row for quest 784 exists (a quester can finish it),
--   or a broken row exists whose reason names a cause (the ticket explains
--   why: any reason beyond the bare stall sentence carries a cause or a
--   refusal, and the quester's own rows record both).
-- Disproven: no completed row exists and every broken row carries only the
--   bare stall sentence.
SELECT '3676' AS ticket,
       CASE
         WHEN t.completed > 0 THEN 'proven'
         WHEN t.broken_naming_a_cause > 0 THEN 'explained'
         ELSE 'no_evidence'
       END AS verdict,
       CONCAT('completed_rows=', t.completed,
              ' broken_rows_naming_a_cause=', t.broken_naming_a_cause) AS evidence
FROM (
  SELECT
    (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
     WHERE quest = 784 AND state = 'completed') AS completed,
    (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
     WHERE quest = 784 AND state = 'broken'
       AND reason <> 'its objectives did not move for 2 hours of play') AS broken_naming_a_cause
) t;
