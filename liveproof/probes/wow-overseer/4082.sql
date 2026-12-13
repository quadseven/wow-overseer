-- ticket: 4082
-- repo: quadseven/wow-overseer
-- 4082 Gadgetzan Water Survey is broken: item 8585 (Tapped Dowsing Widget) has no source.
-- Proven: a completed row for quest 992 exists (a quester can finish it),
--   or a broken row exists whose reason names the unsourced item (the ticket explains why no one can).
-- Disproven: neither a completed row nor a broken row naming the unsourced item exists.
SELECT '4082' AS ticket,
       CASE
         WHEN t.completed > 0 THEN 'proven'
         WHEN t.broken_naming_item > 0 THEN 'proven'
         ELSE 'no_evidence'
       END AS verdict,
       CONCAT('completed_rows=', t.completed,
              ' broken_rows_naming_8585=', t.broken_naming_item) AS evidence
FROM (
  SELECT
    (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
     WHERE quest = 992 AND state = 'completed') AS completed,
    (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
     WHERE quest = 992 AND state = 'broken'
       AND (reason LIKE '%8585%' OR reason LIKE '%no huntable source%')) AS broken_naming_item
) t;
