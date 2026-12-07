-- ticket: 3846
-- repo: quadseven/wow-overseer
-- 3846: Quest 858, Ignition, has never been finished on the dev realm (read 2026-12-07): no
-- character holds a rewarded row for it and the quest ledger holds no completed row. Its only
-- Ignition Key source is one spawn of creature 3445, and every recorded attempt is a two-hour
-- stall or an abandon, so the ticket stays open for a live proof.
-- Proven: someone finished the quest, a rewarded character row or a completed ledger row.
-- No disproven branch: a stall is one attempt, not a fact about the quest, and zero rows only
-- say nobody has finished it yet. Otherwise no_evidence.
SELECT '3846' AS ticket,
  CASE WHEN s.rewarded + s.completed > 0 THEN 'proven' ELSE 'no_evidence' END AS verdict,
  CONCAT('rewarded=', s.rewarded, ' completed_rows=', s.completed,
         ' broken_rows=', s.broken, ' abandoned_rows=', s.abandoned,
         ' holders=', s.holders) AS evidence
FROM (SELECT
  (SELECT COUNT(*) FROM acore_characters.character_queststatus_rewarded r
    WHERE r.quest = 858) AS rewarded,
  (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger l
    WHERE l.quest = 858 AND l.state = 'completed') AS completed,
  (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger l
    WHERE l.quest = 858 AND l.state = 'broken') AS broken,
  (SELECT COUNT(*) FROM acore_characters.overseer_quest_ledger l
    WHERE l.quest = 858 AND l.state = 'abandoned') AS abandoned,
  (SELECT COUNT(*) FROM acore_characters.character_queststatus q
    WHERE q.quest = 858 AND q.status IN (1, 3)) AS holders
) s;
