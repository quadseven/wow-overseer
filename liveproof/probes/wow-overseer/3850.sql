-- ticket: 3850
-- repo: quadseven/wow-overseer
-- 3850 Quest 891 was never finished on the realm: 350 log rows, no rewarded
-- row, and not one log row with its objectives complete, while every single
-- objective has been attained by someone. The fix gives a held quest's turn
-- a deadline, so the box stays open until a ledger row says completed: proven
-- is a completed ledger row (or a rewarded realm row) for quest 891; until
-- then the probe answers no_evidence and carries the stall counts.
SELECT '3850' AS ticket,
       CASE WHEN t.completed > 0 THEN 'proven' ELSE 'no_evidence' END AS verdict,
       CONCAT('log_rows=', t.holders, ' rewarded=', t.rewarded,
              ' objectives_complete=', t.done, ' ledger_completed=', t.completed,
              ' ledger_broken=', t.broken, ' ledger_abandoned=', t.abandoned) AS evidence
FROM (SELECT
        (SELECT COUNT(*) FROM acore_characters.character_queststatus
          WHERE quest = 891) AS holders,
        (SELECT COUNT(*) FROM acore_characters.character_queststatus_rewarded
          WHERE quest = 891) AS rewarded,
        (SELECT COUNT(*) FROM acore_characters.character_queststatus
          WHERE quest = 891 AND status = 1) AS done,
        (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
          WHERE quest = 891 AND state = 'completed') AS completed,
        (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
          WHERE quest = 891 AND state = 'broken') AS broken,
        (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger
          WHERE quest = 891 AND state = 'abandoned') AS abandoned) t;
