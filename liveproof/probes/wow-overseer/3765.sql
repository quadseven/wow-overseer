-- ticket: 3765
-- repo: quadseven/wow-overseer
-- 3765's last box: within 24 hours of deployment, top alchemy in either
-- guild (Cave, Bonkers) shows above 91, then a first Fire Protection Potion
-- (7257) and a first flask of the trips' three (Flask of the Titans 17635,
-- Flask of Distilled Wisdom 17636, Flask of Supreme Power 17637) reach a
-- guild bank. Proven: top alchemy above 91 in either guild AND a Fire
-- Protection Potion AND one of those flasks present in either guild's
-- guild_bank_item rows. Disproven: top alchemy still at or under 91 while a
-- flask-trip cast row (overseer_command, kind 'cast', source 'flasktrip')
-- has sat on the realm for more than 24 hours - the runner is provably live
-- and the skill still flat. The trip row, not the bridge memo row
-- (deployinfo), is the deployment marker: the memo records any restart's
-- start and no commit, so it cannot tell a deployed fix from an unrelated
-- bounce, while a trip row only exists once the fix is live and is never
-- deleted. No evidence: anything else - the window still open, or the skill
-- rose and the deliveries have not landed yet.
SELECT '3765' AS ticket,
       CASE WHEN t.top_alchemy > 91 AND t.fpp > 0 AND t.flasks > 0
            THEN 'proven'
            WHEN t.top_alchemy <= 91 AND t.trip_casts > 0
                 AND t.first_trip_age_h > 24
            THEN 'disproven'
            ELSE 'no_evidence'
       END AS verdict,
       CONCAT('alchemy_cave=', t.cave_top,
              ' alchemy_bonkers=', t.bonkers_top,
              ' top_alchemy=', t.top_alchemy,
              ' fire_protection_potion=', t.fpp,
              ' flasks=', t.flasks,
              ' trip_casts=', t.trip_casts,
              ' first_trip_age_h=', t.first_trip_age_h) AS evidence
FROM (SELECT cave_top, bonkers_top,
             GREATEST(cave_top, bonkers_top) AS top_alchemy,
             fpp, flasks, trip_casts, first_trip_age_h
      FROM (SELECT
              IFNULL((SELECT MAX(cs.value)
                        FROM acore_characters.character_skills cs
                        JOIN acore_characters.guild_member gm
                          ON gm.guid = cs.guid
                        JOIN acore_characters.guild g
                          ON g.guildid = gm.guildid
                        WHERE g.name = 'Cave' AND cs.skill = 171), 0) AS cave_top,
              IFNULL((SELECT MAX(cs.value)
                        FROM acore_characters.character_skills cs
                        JOIN acore_characters.guild_member gm
                          ON gm.guid = cs.guid
                        JOIN acore_characters.guild g
                          ON g.guildid = gm.guildid
                        WHERE g.name = 'Bonkers' AND cs.skill = 171),
                     0) AS bonkers_top,
              (SELECT COUNT(*)
                 FROM acore_characters.guild_bank_item gbi
                 JOIN acore_characters.guild g ON g.guildid = gbi.guildid
                 JOIN acore_characters.item_instance ii
                   ON ii.guid = gbi.item_guid
                 WHERE g.name IN ('Cave', 'Bonkers') AND ii.itemEntry = 7257) AS fpp,
              (SELECT COUNT(*)
                 FROM acore_characters.guild_bank_item gbi
                 JOIN acore_characters.guild g ON g.guildid = gbi.guildid
                 JOIN acore_characters.item_instance ii
                   ON ii.guid = gbi.item_guid
                 WHERE g.name IN ('Cave', 'Bonkers')
                   AND ii.itemEntry IN (17635, 17636, 17637)) AS flasks,
              (SELECT COUNT(*)
                 FROM acore_characters.overseer_command
                 WHERE kind = 'cast' AND source = 'flasktrip') AS trip_casts,
              IFNULL((SELECT TIMESTAMPDIFF(HOUR, MIN(created_at), NOW())
                        FROM acore_characters.overseer_command
                        WHERE kind = 'cast' AND source = 'flasktrip'), 0) AS first_trip_age_h
            ) s) t;
