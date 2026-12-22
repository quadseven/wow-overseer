-- ticket: 3676
-- repo: quadseven/wow-overseer
-- 3676 Quest 784 is broken: Vanquish the Betrayers.
-- Proven: a completed ledger row for quest 784 exists, so a quester can
--   finish it.
-- No evidence: no completed row. A broken row stays a count in the evidence
--   and never proves the box, whatever its reason says: one quester's stall or
--   refusal does not show why no one can finish the quest, and two proven runs
--   close the ticket. It does not disprove the box either, for the same reason.
SELECT '3676' AS ticket,
       CASE WHEN t.completed > 0 THEN 'proven' ELSE 'no_evidence' END AS verdict,
       CONCAT('completed_rows=', t.completed,
              ' broken_rows=', t.broken) AS evidence
FROM (
  SELECT
    (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
     WHERE quest = 784 AND state = 'completed') AS completed,
    (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
     WHERE quest = 784 AND state = 'broken') AS broken
) t;
