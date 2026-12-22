# Molten Core clean-pull death check

The remaining live criterion in [#2594](https://github.com/quadseven/wow-overseer/issues/2594)
depends on raid attempts after the encounter changes roll out. Observe an
ordinary raid with naturally progressed characters and gear. Use read-only
realm queries and the worldserver encounter logs.

## Identify the pull

1. Confirm the running build includes the relevant changes for the encounter
   and record its build revision. A merged change alone does not establish
   rollout.
2. Use the raid timeline and encounter logs to identify the raid, instance
   and boss. Record the UTC start (engage) and end (kill or encounter credit)
   of one completed attempt, along with the participating raid roster. Keep
   wipes and earlier attempts outside this window.
3. Confirm that death sampling covered the entire attempt. The death ledger
   lacks an instance ID, so correlate the roster and UTC window with the
   encounter log. An empty death result can count as zero only after the
   encounter and telemetry coverage are confirmed.

## Count deaths

Run `DESCRIBE overseer_death` before the first check. Substitute the confirmed
UTC pull times and the full participating roster for the example values. Use
one query per encounter. Compare the result with the logs for any deaths on
the end timestamp, which can include events immediately after the kill.

```sql
SELECT killer_entry, killer_name, COUNT(*) AS deaths
FROM overseer_death
WHERE map = 409
  AND created_at >= '2000-01-01 00:00:00'
  AND created_at <= '2000-01-01 00:10:00'
  AND character_name IN ('Exampleone', 'Exampletwo')
GROUP BY killer_entry, killer_name
ORDER BY deaths DESC, killer_entry, killer_name
LIMIT 100
```

If the result reaches the limit, page through the grouped results before
using the counts. Use combat-log attribution where the ledger does not name
the killing mechanic. Preserve separate counts for each pull and each category
required by the ticket.

| Ticket | Death bound for the confirmed attempt |
| --- | --- |
| [#2107](https://github.com/quadseven/wow-overseer/issues/2107) | At most two per boss. Check the ticket's killer names: Lucifron, Gehennas, Shazzrah, Flamewaker Protector and Flamewaker. Use the encounter record to associate add deaths with the right pull. |
| [#2108](https://github.com/quadseven/wow-overseer/issues/2108) | At most two per boss. Report the queried entries separately: Baron Geddon (12056), Sulfuron Harbinger (12098) and Flamewaker Priest (11662). Include priest-caused deaths when evaluating the Sulfuron encounter. |
| [#768](https://github.com/quadseven/wow-overseer/issues/768) | At most two deaths per Magmadar kill. Check main-tank fear separately in the encounter log. |
| [#770](https://github.com/quadseven/wow-overseer/issues/770) | At most two deaths per Garr kill from Firesworn eruptions and Garr's mechanics combined. |
| [#767](https://github.com/quadseven/wow-overseer/issues/767) | The Majordomo live follow-up calls for at most three deaths when all eight adds are defeated, with zero reflected-damage deaths. Verify the add and damage attribution in the encounter log. |
| [#766](https://github.com/quadseven/wow-overseer/issues/766) | Zero Magma Blast deaths and at most two Lava Burst deaths per Ragnaros kill. Attribute each to the spell using the combat log. |

Record the build, encounter and UTC window, aggregate counts, and the
evidence for spell attribution with the corresponding ticket. Exclude live
character identifiers from public evidence. Leave the parent box open while
any required encounter is missing, coverage or attribution is incomplete, or
a count exceeds its bound. The individual tickets also track mechanic, log,
and testdeck requirements.
