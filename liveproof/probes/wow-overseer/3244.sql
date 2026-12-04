-- ticket: 3244
-- repo: quadseven/wow-overseer
-- 3244: LBRS out-of-range stall. Fix shipped on wow-dev 2026-11-29 (commit c2bd0b88).
-- Proven: a post-ship LBRS guild run with bosses_done >= 2 (past Omokk) and zero
-- RepeatedTimeout ... out of range stops since the ship. Disproven: any post-ship
-- LBRS run with RepeatedTimeout ... out of range. Otherwise no_evidence.
SELECT '3244' AS ticket,
  CASE WHEN s.post_stalls > 0 THEN 'disproven'
       WHEN s.post_runs > 0 AND s.post_past_omokk > 0 THEN 'proven'
       ELSE 'no_evidence' END AS verdict,
  CONCAT('pre_stalls=', s.pre_stalls, ' post_runs=', s.post_runs,
         ' post_past_omokk=', s.post_past_omokk, ' post_stalls=', s.post_stalls) AS evidence
FROM (SELECT
  (SELECT COUNT(*) FROM acore_characters.overseer_guild_run r
    WHERE r.keyword = 'lower-blackrock-spire'
      AND r.created_at < '2026-11-29 00:00:00'
      AND r.why LIKE '%RepeatedTimeout%out of range%') AS pre_stalls,
  (SELECT COUNT(*) FROM acore_characters.overseer_guild_run r
    WHERE r.keyword = 'lower-blackrock-spire'
      AND r.created_at >= '2026-11-29 00:00:00') AS post_runs,
  (SELECT COUNT(*) FROM acore_characters.overseer_guild_run r
    WHERE r.keyword = 'lower-blackrock-spire'
      AND r.created_at >= '2026-11-29 00:00:00'
      AND r.bosses_done >= 2) AS post_past_omokk,
  (SELECT COUNT(*) FROM acore_characters.overseer_guild_run r
    WHERE r.keyword = 'lower-blackrock-spire'
      AND r.created_at >= '2026-11-29 00:00:00'
      AND r.why LIKE '%RepeatedTimeout%out of range%') AS post_stalls
) s;
