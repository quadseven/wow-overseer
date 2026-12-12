# Quest 786 world-row query capture

Captured with read-only `wowsql` from `acore_world` on 2026-12-12. The regression fixture in `tests/test_quest_786_thwarting_kolkar.py` uses these values; the SQL and rows below are the source for its hand-built test catalogue.

## Quest objectives

Query: `SELECT ID, RequiredNpcOrGo1, RequiredNpcOrGoCount1, RequiredNpcOrGo2, RequiredNpcOrGoCount2, RequiredNpcOrGo3, RequiredNpcOrGoCount3, RequiredNpcOrGo4, RequiredNpcOrGoCount4 FROM quest_template WHERE ID = 786`

| ID | RequiredNpcOrGo1 | Count1 | RequiredNpcOrGo2 | Count2 | RequiredNpcOrGo3 | Count3 | RequiredNpcOrGo4 | Count4 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 786 | -3189 | 1 | -3190 | 1 | -3192 | 1 | 0 | 0 |

## Attack Plan templates

Query: `SELECT entry, type, name FROM gameobject_template WHERE entry IN (3189, 3190, 3192) ORDER BY entry`

| entry | type | name |
| ---: | ---: | --- |
| 3189 | 10 | Attack Plan: Valley of Trials |
| 3190 | 10 | Attack Plan: Sen'jin Village |
| 3192 | 10 | Attack Plan: Orgrimmar |

## Attack Plan spawns

Query: `SELECT guid, id, map, position_x, position_y, position_z FROM gameobject WHERE id IN (3189, 3190, 3192) ORDER BY guid`

| guid | id | map | x | y | z |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 12388 | 3189 | 1 | -1056.98 | -4596.39 | 25.8219 |
| 12389 | 3190 | 1 | -917.836 | -4482.29 | 29.5817 |
| 12390 | 3192 | 1 | -974.429 | -4406.92 | 29.2641 |

## Lar Prowltusk

Query: `SELECT guid, id, map, position_x, position_y, position_z, MovementType FROM creature WHERE guid = 4699`

| guid | id | map | x | y | z | MovementType |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4699 | 3140 | 1 | -774.774 | -4830.36 | 19.8326 | 2 |
