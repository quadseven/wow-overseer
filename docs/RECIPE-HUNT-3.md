# Dire Maul recipe hunt and live verification

For [recipe hunt 3](https://github.com/quadseven/wow-overseer/issues/2422), use the normal trade ladder and supervised dungeon campaigns. Before a trip, name the party lead in the run plan and record the resulting run IDs with the ticket evidence. Include failed or abandoned runs in that list.

## Plan the trips

- Take Dire Maul West for Magister Kalendris if the tailoring pattern is still needed. Check Og and Oz for pattern 22309 before booking a farm. Tailoring 300 is required to learn it.
- Take Dire Maul East for Pusillin when a guild cook can use recipe 18267 at Cooking 275.
- Bring eligible libram holders and their reagents to Lorekeeper Lydros when the trip reaches the library. Check the personal bank before departure and withdraw the required items through ordinary gameplay. For lesser librams, take the corresponding trip to Mathredis Firestar in Burning Steppes and bring the quest's fee. Enchanting skill is unnecessary for the libram exchange.
- For Sunken Temple, Gnomeregan, Scarlet Monastery and Deadmines, only schedule a pattern run if the intended crafter has the matching profession and is within 20 points of the recipe's required rank. Check for a held copy before booking.

Use the quest template to check each hand-in's required quantities, quest fee and reward. Match `RequiredItemIdN` to `RequiredItemCountN`:

```sql
SELECT ID, LogTitle, RewardMoney, RewardItem1,
       RequiredItemId1, RequiredItemCount1, RequiredItemId2, RequiredItemCount2,
       RequiredItemId3, RequiredItemCount3, RequiredItemId4, RequiredItemCount4
FROM quest_template
WHERE ID IN (4463,4481,4482,4483,4484,7483,7484,7485)
ORDER BY ID
LIMIT 8
```

Run that query with `wowsql -D acore_world`. Voracity offers a choice of rewards. The Dire Maul recipes and the finished bag are distinct items:

| Item | Entry | Learned spell |
| --- | --- | --- |
| Pattern: Big Bag of Enchantment | 22309 | 27660 |
| Big Bag of Enchantment | 22249 | |
| Recipe: Runn Tum Tuber Surprise | 18267 | 22761 |

## Verify live acceptance

Run the following with the character database selected. Check each table with `DESCRIBE` before relying on its columns.

### The bag was learned, crafted, and equipped

The learner must be Og or Oz. The bag can be equipped by its recipient. Join the equipped bag's creator to the eligible learner to verify provenance. Slots 19 through 22 are worn bag positions.

```sql
SELECT maker.name AS crafter, wearer.name AS wearer, ci.slot
FROM item_instance i
JOIN characters maker ON maker.guid = i.creatorGuid
JOIN character_spell s ON s.guid = maker.guid AND s.spell = 27660
JOIN character_inventory ci ON ci.item = i.guid
JOIN characters wearer ON wearer.guid = ci.guid
WHERE i.itemEntry = 22249 AND ci.bag = 0 AND ci.slot BETWEEN 19 AND 22
  AND maker.name IN ('Og','Oz')
ORDER BY maker.name, wearer.name, ci.slot
LIMIT 20
```

### A raider applied the arcanum

Read quest rewards and head or leg enchantments for the raider who received the arcanum. Replace the sample character with the named recipient from the run record and compare the permanent enchant before and after application. Worn item slots 0 and 6 are head and legs. Match the permanent enchant ID to the reward item's spell effect in the realm's client data, and include the hand-in or reward record in the evidence. A held arcanum or a completed hand-in alone leaves the application box open.

```sql
SELECT c.name, q.quest
FROM character_queststatus_rewarded q
JOIN characters c ON c.guid = q.guid
WHERE c.name = 'Oz' AND q.quest IN (4463,4481,4482,4483,4484,7483,7484,7485)
ORDER BY q.quest
LIMIT 8
```

```sql
SELECT c.name, ci.slot, i.itemEntry,
       SUBSTRING_INDEX(i.enchantments, ' ', 1) AS permanent_enchant
FROM characters c
JOIN character_inventory ci ON ci.guid = c.guid
JOIN item_instance i ON i.guid = ci.item
WHERE c.name = 'Oz' AND ci.bag = 0 AND ci.slot IN (0,6)
ORDER BY ci.slot
LIMIT 2
```

### A guild cook learned Runn Tum Tuber Surprise

```sql
SELECT c.name, k.value AS cooking, s.spell
FROM character_spell s
JOIN characters c ON c.guid = s.guid
JOIN character_skills k ON k.guid = c.guid AND k.skill = 185
JOIN guild_member g ON g.guid = c.guid
WHERE s.spell = 22761 AND g.guildid IN (
    SELECT gm.guildid
    FROM guild_member gm
    JOIN characters member ON member.guid = gm.guid
    WHERE member.name IN ('Og','Oz')
)
ORDER BY c.name
LIMIT 30
```

### Every ticket run names its supervisor

Read the ended run report for each recorded run ID and confirm its `Run supervisor` line matches the party lead. Use the ledger query below with the ticket's actual IDs to find the matching records. If the report is unavailable or shows `not recorded`, keep that run's proof open.

```sql
SELECT id, campaign_id, run_number, leader_name, portal_keyword, state, outcome
FROM overseer_dungeon_run
WHERE id IN (0)
ORDER BY id
LIMIT 30
```
