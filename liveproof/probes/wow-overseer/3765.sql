-- ticket: 3765
-- repo: quadseven/wow-overseer
-- 3765's last box: within 24 hours of deployment, top alchemy in either
-- guild (Cave, Bonkers) shows above 91, then a first Fire Protection Potion
-- (7257) and a first flask of the trips' three (Flask of the Titans 17635,
-- Flask of Distilled Wisdom 17636, Flask of Supreme Power 17637) reach a
-- guild bank.
-- Proven: top alchemy above 91 in either guild AND the trip runner has an
-- applied cast (overseer_command, kind 'cast', source 'flasktrip', status
-- 'applied') AND a guild bank holds one of those flasks made by a character
-- with such a cast AND a guild bank holds a Fire Protection Potion made by a
-- member of either guild. Requiring the maker (item_instance.creatorGuid)
-- keeps bought, looted or traded stock out: a flask counts only when the
-- runner's own crafter made it. The potion is read by maker, not by trip,
-- because the entry potion's trip stands down until its reagent counts are
-- verified (flasktrip.TRIPS), so it can reach the bank by a guild crafter's
-- own hand.
-- Disproven: none. The trip runner keeps its state in memory and writes a
-- row only at CAST, its last gate, which needs rank 165 or more, so no row
-- the realm keeps can say "the runner is live and alchemy is still flat".
-- A broken deployment shows as no_evidence; the evidence keeps the bank's
-- total flask and potion stock beside the made-by counts so a reader can
-- see what was already there.
-- No evidence: anything else.
SELECT '3765' AS ticket,
       CASE WHEN t.top_alchemy > 91 AND t.trip_casts > 0
                 AND t.trip_flasks > 0 AND t.guild_fpp > 0
            THEN 'proven'
            ELSE 'no_evidence'
       END AS verdict,
       CONCAT('alchemy_cave=', t.cave_top,
              ' alchemy_bonkers=', t.bonkers_top,
              ' top_alchemy=', t.top_alchemy,
              ' trip_casts_applied=', t.trip_casts,
              ' first_trip_cast_age_h=', t.first_trip_age_h,
              ' flasks_made_by_trip=', t.trip_flasks,
              ' flasks_in_bank=', t.bank_flasks,
              ' fire_protection_made_by_guild=', t.guild_fpp,
              ' fire_protection_in_bank=', t.bank_fpp) AS evidence
FROM (SELECT cave_top, bonkers_top,
             GREATEST(cave_top, bonkers_top) AS top_alchemy,
             trip_casts, first_trip_age_h, trip_flasks, bank_flasks,
             guild_fpp, bank_fpp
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
                 FROM acore_characters.overseer_command
                 WHERE kind = 'cast' AND source = 'flasktrip'
                   AND status = 'applied') AS trip_casts,
              IFNULL((SELECT TIMESTAMPDIFF(HOUR, MIN(created_at), NOW())
                        FROM acore_characters.overseer_command
                        WHERE kind = 'cast' AND source = 'flasktrip'
                          AND status = 'applied'), 0) AS first_trip_age_h,
              (SELECT COUNT(*)
                 FROM acore_characters.guild_bank_item gbi
                 JOIN acore_characters.guild g ON g.guildid = gbi.guildid
                 JOIN acore_characters.item_instance ii
                   ON ii.guid = gbi.item_guid
                 JOIN acore_characters.characters c
                   ON c.guid = ii.creatorGuid
                 WHERE g.name IN ('Cave', 'Bonkers')
                   AND ii.itemEntry IN (17635, 17636, 17637)
                   AND c.name IN (SELECT oc.target_name
                                    FROM acore_characters.overseer_command oc
                                    WHERE oc.kind = 'cast'
                                      AND oc.source = 'flasktrip'
                                      AND oc.status = 'applied')) AS trip_flasks,
              (SELECT COUNT(*)
                 FROM acore_characters.guild_bank_item gbi
                 JOIN acore_characters.guild g ON g.guildid = gbi.guildid
                 JOIN acore_characters.item_instance ii
                   ON ii.guid = gbi.item_guid
                 WHERE g.name IN ('Cave', 'Bonkers')
                   AND ii.itemEntry IN (17635, 17636, 17637)) AS bank_flasks,
              (SELECT COUNT(*)
                 FROM acore_characters.guild_bank_item gbi
                 JOIN acore_characters.guild g ON g.guildid = gbi.guildid
                 JOIN acore_characters.item_instance ii
                   ON ii.guid = gbi.item_guid
                 JOIN acore_characters.guild_member gm
                   ON gm.guid = ii.creatorGuid
                 JOIN acore_characters.guild mg
                   ON mg.guildid = gm.guildid
                 WHERE g.name IN ('Cave', 'Bonkers')
                   AND mg.name IN ('Cave', 'Bonkers')
                   AND ii.itemEntry = 7257) AS guild_fpp,
              (SELECT COUNT(*)
                 FROM acore_characters.guild_bank_item gbi
                 JOIN acore_characters.guild g ON g.guildid = gbi.guildid
                 JOIN acore_characters.item_instance ii
                   ON ii.guid = gbi.item_guid
                 WHERE g.name IN ('Cave', 'Bonkers')
                   AND ii.itemEntry = 7257) AS bank_fpp
            ) s) t;
