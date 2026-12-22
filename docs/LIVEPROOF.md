# Live proof probes

Many tickets end in a "Live:" box that a read-only SELECT can settle. A probe is that SELECT, kept in `liveproof/probes/<repo>/<ticket>.sql`, so a schedule can evaluate it instead of a person. Ticket: wow-overseer#2125.

## Add a probe

1. Create `liveproof/probes/wow-overseer/<ticket>.sql` (or `mod-overseer/`).
2. Start with the header, then a comment saying what proves and what disproves:

   ```sql
   -- ticket: 1234
   -- repo: quadseven/wow-overseer
   -- What the Live box asks; proven when ...; disproven when ...
   SELECT '1234' AS ticket, CASE ... END AS verdict, CONCAT(...) AS evidence;
   ```

3. The statement returns exactly one row with three columns: `ticket` (the same number as the file name), `verdict` (`proven`, `disproven` or `no_evidence`) and `evidence` (counts and ids that let a reader check the verdict).
4. Say `proven` only when the query alone settles the Live box. If the proof also needs a log line, leave the ticket manual.
5. Run `python3 -m unittest tests.test_liveproof`. It parses every probe and checks the header.

Remove a probe when its ticket closes.

## The read-only rule

`liveproof/run.py` parses each file with sqlglot and refuses anything that is not exactly one plain SELECT: writes, a second statement, `SELECT ... INTO`, locking reads, a UNION, and functions such as `SLEEP` or `LOAD_FILE`. Missing sqlglot is an `error` verdict and no query is sent. The lane check uses `scripts/check-locally.sh all` to install the same pinned dependencies as CI. A refused or failing probe is recorded as an `error` verdict and never reaches the database. Use a database account with SELECT only; the connection also sets `SESSION TRANSACTION READ ONLY`.

## Run

```
LIVEPROOF_DB_HOST=... LIVEPROOF_DB_USER=... LIVEPROOF_DB_PASSWORD=... python3 liveproof/run.py
```

This needs PyMySQL and sqlglot (`tests/requirements.txt`). It writes `liveproof/verdicts/verdicts-<UTC time>.json` (or `--out DIR`, `LIVEPROOF_OUT`) and exits 0. The directory is git-ignored.

## The two-run rule

One run can be a batch artifact. `liveproof/report.py` reads the two newest verdict files and lists the tickets that are `proven` in both. Only those qualify to close.

```
python3 liveproof/report.py            # dry run: prints the gh commands
python3 liveproof/report.py --apply    # comments the evidence, then closes
```

Without `--apply` nothing is commented or closed. With it, an issue that is already closed is skipped, and a failed comment stops the close.

The CronJob that runs the probes on a schedule is a follow-up.

## Fix probes: did a merged fix change the realm? (#4453)

The probes above settle one ticket's box. A fix probe asks a different question: this fix is in the running image, so did the realm change? `fixproof.py` decides the verdict from counts.

A new probe is a new file, `fixprobes/pr<number>.py`, named for the pull request that carries the fix, and its test is `tests/test_fixprobe_<number>.py`. No list names the files: the bridge, the site and the tests read the package, so two pull requests do not touch the same line. The docstring of `fixprobes/__init__.py` is the guide to writing one. A file with no probe, with two, or with another pull request's number is refused when the package is read, so it fails the suite.

| | Question | Where it runs | What it cannot say |
|---|---|---|---|
| A decree (`data/decrees/`, [EPHEMERAL.md](EPHEMERAL.md)) | Does the change cause the effect, against a control? | An ephemeral world with a cast and state it arranges | Whether the case comes up on the live realm, or the fix reaches it there |
| A ticket probe (`liveproof/probes/`) | Is this ticket's Live box true now? | The live realm, when someone runs it | Which deploy made it true |
| A fix probe (`fixprobes/`) | Since this fix went live, did its effect appear? | The live realm | What else changed in the same window: it has no control but the same count from before the fix |

A probe names the path its fix covers, counts the chances the fix had and the effects it shows, and carries both counts from the same length of time before the fix. The verdicts:

| Verdict | Meaning |
|---|---|
| UNREAD | A read failed; the reason holds the error |
| NOT DEPLOYED | The running build does not hold the fix |
| UNPROVEN | The count from before the fix already met the expectation |
| NO CHANCE | Nothing the fix covers has come up |
| WAITING | The window is not full, or the chances are too few to decide |
| LIVE | The expected effect is there |
| NO EFFECT | The window is full, the chances came, and the effect is absent |

`tests/test_fixprobes.py` refuses a probe that would read UNPROVEN, one whose earlier window held no chance, and one that names no path.

The bridge reads every probe two minutes after it starts and then every 30 minutes (`fixpass.py`), each on its own read-only connection with an 8 second limit per read. A fix went live when a bridge first started with its probe. That time is kept in `overseer_bridge_memo` and does not move on a restart or a later deploy; a build without the probe clears it. A verdict that turns to NO EFFECT is one WARNING line with the ticket and the newest rows, and is said again only once the fix has been LIVE in between.

`GET /api/v2/live-proof` lists every fix with its verdict, its numbers and when it went live. A verdict no pass has renewed for 75 minutes reads UNREAD there, so a stopped bridge leaves no LIVE standing.
