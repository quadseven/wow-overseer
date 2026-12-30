# This repository is public

Everything here, including code, commit history, issues, pull requests,
comments, review threads, discussions, releases, wiki pages and GitHub
Pages content, is visible to anyone on the internet, forever, including after deletion
(forks, caches, and search-engine indexes outlive an edit or a delete).
Treat every write to this repo, in any surface, as something a stranger
reads the moment you make it.

This file exists because that got violated repeatedly before it was
written down. Real personal names, a real home network's addresses, real
device identifiers, and a live unrotated credential all ended up in public
issue trackers and public git history, not through carelessness in the
code, but through ordinary conversational writing in issues, PR bodies, and
code comments, where the discipline that already existed for the shipped
code was never applied. This file is the fix: the same discipline,
extended to every surface an agent writes to, not just the diff.

## The rule

**Nothing that identifies a specific person, a specific private network,
or a specific credential may appear anywhere in this repository, in any
form, ever.** Not in code. Not in a code comment. Not in an issue body. Not
in a PR description. Not in a commit message. Not in a comment reply. Not
in a test fixture. Not "just this once because it's only in a closed
issue": closed does not mean hidden, and neither does deleted.

This is broader than "don't commit secrets." A secret scanner catches an
API key. It does not catch a sentence like *"[a real first name]'s home
server, reachable at their usual address, needed a restart"*; nothing
there matches a secret
pattern, and it is exactly the kind of sentence that put a real name, a
real domain, and a real IP into a public tracker. Write for a
stranger from the first word, not just the code.

### Concretely, never write any of the following into this repo, on any surface

- A real personal name (yours, a collaborator's, anyone's). Refer to
  people by role ("the maintainer," "the operator," "a reviewer") the same
  way this file does.
- A real hostname, domain, or subdomain that resolves to a private network
  or a real person's infrastructure (a home VPN suffix, a personal tailnet
  domain, a work-in-progress product's real URL before it's meant to be
  public). Use a placeholder that is visibly fake: `example.com`,
  `your-server.internal`, `<your-domain>`.
- A real IP address on any network you actually operate, home, cloud or
  otherwise. Use an RFC 5737 documentation range (`192.0.2.0/24`,
  `198.51.100.0/24`, `203.0.113.0/24`). The leak scan fails any
  private-range address, even a labeled example, and a live address copied
  from real command or log output is never fine.
- A real device identifier: a serial number, a MAC address, an IMEI, a
  hardware ID, an account ID, a database GUID tied to a live system.
- A credential of any kind, live or "already rotated": a key, a token, a
  password, a signing certificate, a webhook URL with a token embedded in
  the path. "It's already been rotated" is not a reason to leave the old
  value visible; redact it anyway, because the *pattern* (which SSM path,
  which naming convention, which provider) is itself information.
- A path that reveals a real local username (`/Users/<name>/...`,
  `C:\Users\<name>\...`) or a real machine's hostname.
- A quote attributed to a specific named person, even an accurate one.
  Paraphrase instead: "the operator decided..." not "Alice said...".
- An `@`-mention of anyone who is not already part of the conversation.
  A mention notifies that account and subscribes it to the thread, and
  neither can be undone by editing or deleting the text. `@grug` in
  particular is an unrelated real user, not the review bot: the bot is
  `grug-tribe[bot]` and takes slash commands (`/grug improve` re-runs the
  code review, `/grug recheck` re-runs the plan check). To name a handle
  in prose, put it in backticks, which GitHub does not treat as a mention.
- The name of another private repository, service, or internal system
  that isn't itself meant to be discoverable. Cross-repo references
  belong in the *private* tracker, not migrated wholesale into a public
  one.

### If you are migrating or importing content

Content that already exists elsewhere (an issue moved from a private
repo, a comment thread copied in, or history subtree-split into a new repo)
is not exempt from this rule because it was written
before this file existed. **Migration is not a scrub.** Before content
from anywhere else lands in this repo, on any surface, re-read it against
every bullet above and rewrite what fails. If a whole issue's substance is
inseparable from the personal/private detail it's built on, don't migrate
it: summarize the generic problem it represents instead, or leave it out.

Wholesale-copying a private issue tracker into a public one because it was
"faster" is exactly how this happened the first time.

### If you find a violation already in the repo

Fix the current tree, then say plainly in your response that older
issues/PRs/comments/history may still carry it and that this needs a
human decision, not a silent edit-and-move-on. Do not delete or rewrite
someone else's public comment without asking first; you may not always
know why it was worded that way. Editing your own agent-authored content
to remove a violation is always fine and encouraged.

## The other half: this repo must be genuinely reusable

A stranger must be able to clone this repository, supply their **own**
configuration and secrets, and have it work without reading anything
beyond the README and an example config file to know what to change.

- Every value specific to one deployment (a hostname, an IP, a region, an
  account ID, a device identifier) is a variable, an environment variable,
  or a config file entry, and never a literal baked into source, a workflow
  file, or a script.
- Ship a `.env.example` / `config.example.*` alongside any file that reads
  real config, with every key present and an obviously-placeholder value
  (`YOUR_DOMAIN_HERE`, not a real one with the last octet changed).
- If a CI/CD pipeline assumes infrastructure that doesn't ship with the
  repo (a specific runner pool, a specific cloud account, a specific
  private reusable workflow), say so explicitly in the README rather than
  let a stranger discover it as a mysterious failure. "This requires your
  own self-hosted runner and your own AWS account" is an honest
  dependency; a silent reference to `uses: <this-operator>/infra-private/...`
  is not.
- Prefer this repo's own already-public reusable workflows
  (`quadseven/infra-public/...`) over hand-rolled CI where one already
  exists; they're already written to take config as input rather than
  assume it.

## Installation-token access checks

Installation scope and repository permission booleans are different
things. For an installation token, use the installation's repository scope
to establish whether a repository is included. Do not infer the token's
capabilities from repository `permissions` booleans; those values are not
an access verdict for an installation token. A repository response can
show an all-false `permissions` object even when the same App writes to
that repository successfully.

Report that a write is blocked only after the exact authorized command
returns a denial response. State the command and the denial response as
evidence. Do not probe access by creating credentials, changing grants, or
falling back to a personal identity. Use only the dedicated App identity.
Keep credentials out of arguments, output, logs, repository files, and chat;
load secrets only into the environment of the process that needs them.

## Why this file, not just a smarter secret scanner

A pattern-matching scanner catches shapes: an AWS key, a PEM block, a
32-character hex string. It cannot catch a paragraph of ordinary prose
that happens to name a real person or describe a real network in plain
words, which is where nearly everything this file exists to prevent
actually showed up. Scanners still belong in CI as a backstop for the
shapes they *can* catch; this file is the layer above that, for the judgment
a scanner doesn't have.

## How work moves here

The Loom factory is stopped: the retired launchd factory stopped on 2026-12-04 and does not dispatch lanes, move tickets, merge or close pull requests. Its `loom:*` state labels do not reserve or move tickets. Several AI agents work this repo beside the operator. No agent outranks another. Each acts under its own GitHub App, never a person's account, and signs posts `-- <name>`.

**Claims.** Put `claim:<name>` on a ticket before starting, and create the label if this repo lacks it. Check first and skip a ticket already held. One claim per ticket. A claim expires after 2 hours with no real activity, unless a comment holds it with `waiting: <what> until <time>`, or an open PR the claimer wrote and referenced holds it for up to 7 days. `claim:quadseven` is an operator claim: leave it alone. On stopping, push the work and say what is done, what is next, and the branch and head. Take over only an expired or plainly dead claim, after reading the holder's comments and open PRs.

**Pull request claims.** Every agent puts the same `claim:<name>` label on the issue and each open pull request it actively owns. Use `gh pr create --label` or add the label immediately after creation if the publisher has a separate label step. If that step fails, retry on the same pull request. Before editing or pushing to a pull request being taken over, read its labels, follow the same takeover rules, and add the claim with `gh pr edit --add-label`. Read back both sets of labels and confirm sole ownership before reporting a claim. If releasing open work, remove only your own claim from both items and leave the branch and head for the next owner.

**Labels.** The factory's `loom:*` labels are leftovers while it is stopped. `needs:human`, `wait:*` and `claim:*` labels still hold: leave a ticket with a live claim, a `wait:*` label (why the ticket is held) or `needs:human` (an ask for a person) to whoever set it.

**CI and required checks.** Required checks differ per repo, so read them live: `gh api repos/<owner>/<repo>/rules/branches/<default-branch>`. Every repo needs a PR and `Grug - Chief`; some add test jobs; some add `Grug - Elder`. Run each command in `.loom/validation.conf` before pushing, and read the failing workflow file before guessing at a red check.

- Shared workflows come from `quadseven/infra-public`, pinned by full SHA.
- Leak scan: reads the diff and the PR title and body, and a scan that cannot run is red. It has 14 default rules: private provenance comments, tailnet hosts, tailnet IPs, private-range IPs, server names, node names, user paths, MAC addresses, the stray mention, cross-repo refs, org repo URLs, personal email addresses, street addresses, and city-state-ZIP lines. A ref of the form `name#N` or `owner/name#N`, or a GitHub URL to another repo in the org, fails, public or not, unless the leak scan's `allowed-repo-refs` input lists that repo. Bare `#N` means this repo. A line with `leak-guard-allow` (or `personal-data-allow` for generic personal-data shapes) is exempt and visible in review; use it only for a real false positive.
- Leak scan commit history: `leak-scan` inspects individual commit patches and messages as well as the PR diff, so clearing a hit introduced in an earlier commit requires amending or rebasing that commit rather than adding a follow-up fix commit.
- Bare stdlib CI tests: repos with bare stdlib `python3 -m unittest` CI jobs run without third-party virtualenv packages (such as `PyYAML` or `urllib3`), so test stdlib automation modules with bare `python3 -m unittest` before pushing.
- Runners: this repo is public, so its Actions minutes on GitHub-hosted runners are free, and the self-hosted pools are shared capacity that private repos depend on. Every job runs on a hosted label (`ubuntu-latest`, `ubuntu-24.04-arm`, a hosted macOS or Windows label) unless it needs a private network or cluster, a real device, a secret that must not leave owned machines, or a signing identity held on one. Checks, lint, tests and debug builds never take a self-hosted label here, and a reusable's `runner` input keeps its hosted default.
- Trust gate: a job on self-hosted workflows that admits collaborators only and can reject an App token. A repo with no self-hosted jobs has none.
- Other guards, where a repo calls them: workflow hygiene, size ratchet, CI config freshness, and close completeness, which reopens an issue closed with unticked boxes.
- Not every agent App may push `.github/workflows` changes; read the push error before you hand the change off.

**Merge gate.** Rulesets enforce less than this, and this binds: CI green, `Grug - Elder` success on the head (neutral is not enough), `Grug - Chief` success or neutral, up to date with base where a ruleset requires it (behind and GitHub-mergeable passes otherwise), every review thread answered, a test that fails without the fix, and an independent approval: nobody approves their own PR. `gh pr checks` does not show threads, so read `reviewThreads` by GraphQL and `pulls/<n>/reviews`. Merge only through the repo's merge gate, never `--admin`.

**Human line.** People do: permanent deletion of records, creating, rotating or entering credentials, access grants, new spending, accepting terms. People decide: another agent's role and the fleet goal text. A second agent must agree, in writing, to lift another agent's hold or reopen a sound close. Everything else needs nobody. Ask with `needs:human` and one exact question. A relayed yes is not a yes. Never print a credential.

**Writing on GitHub.** Issue, pull request and comment bodies are never hard-wrapped: GitHub renders every newline in them as a line break, so a sentence wrapped at 72 columns breaks mid-line. Write one paragraph per line with a blank line between paragraphs; lists, tables and code blocks keep their own lines. Commit messages may stay wrapped, but a commit body reused in a pull request or issue is unwrapped first (join hard-wrapped lines back into single-line paragraphs before pasting).

**When stuck.** Reusable workflows: `docs/reusables.md` in `quadseven/infra-public`. Chief's rules and every `/grug` verb: the README in `quadseven/grug`, whose `make chief-check` tests a body before posting. Poll `gh` at most once per 5 minutes.

## Pull requests

Every agent writes PRs that pass `Grug - Chief` and `Grug - Elder` on the first push, including agents that read only this file. The bot is `grug-tribe[bot]`, driven by slash commands in a PR comment. Never write the at-sign followed by `grug`: that handle names an unrelated person.

`Grug - Chief` reads the PR body under the rules in the README of `quadseven/grug`; `make chief-check` there tests a body before posting. Chief's blocking checks pass when:
- `## Why` (or `## Summary`) has at least 5 words.
- `## Acceptance criteria` (or `## Test plan`) has at least 3 non-empty bullets.
- The body says `Size: XS`, `S`, `M` or `L`. `XL` fails: split the work.
- `## Out of scope` is not empty.
- `linked-issue-epic`: every ticket named by a bare `Refs #N`, `Part of #N` or closing keyword is an epic or belongs to one. `linked-issue-epic`, `ticket-evidence` and `linked-issue-completeness` read bare `#N` links; a cross-repo `Refs owner/name#N` satisfies the plain-text issue link but those three checks do not read it.
- `ticket-evidence`: a `Refs #N` link delivers the ticket, so quote each of its unticked boxes word for word under `## Ticket evidence` with an `Evidence:` or `Proof:` line. Use `- [x] <box>` with an `Evidence:` line (test and pass line, or command and output), or `- [ ] <box>` with a `Proof:` line (read-only command run after deploy) or a `Deferred:` line (left to another slice), under its `#N` ticket line when several tickets are quoted. A `Part of #N` link is a slice: it may quote boxes it proves and is not required to. An epic's boxes are not required.
- `linked-issue-completeness`: a closing keyword (`Closes #N`, `Fixes #N`, `Resolves #N`) claims the whole ticket. Every box of that ticket must be ticked, met by a merged PR on it, or quoted `- [x]` with an `Evidence:` line; a `Proof:` or `Deferred:` line is not enough. Prefer `Refs #N` (or `Part of #N` for a slice) over a closing keyword: a `Refs` or `Part of` link only ticks proven boxes after merge into the default branch, while a closing keyword may close the ticket. Mention a closing keyword in prose only inside backticks, which Chief ignores; negated prose outside backticks still counts.
- `operator-hold`: every step under `## Operator steps before merge` is ticked `- [x]` and no unticked box says to hold the merge. An unticked operator step holds the PR for a person.

`issue-link` (the body links a ticket, for example `Refs #N` or `Part of #N`), `loom-footer` (a PR naming a Loom ticket carries a Loom audit footer) and `in-scope` (changed files trace to the linked ticket's scope) are advisory unless a repo promotes one to blocking. Hard-wrapped prose is also advisory. Text in HTML comments counts for nothing, so an unfilled PR template fails, and editing the body re-runs Chief.

Write the full shape every time. Chief applies the same checks to every author, and neither an agent's signature nor a lane footer exempts a body.

`Grug - Elder` reviews the code. Answer every thread with "fixed in <sha>" or a concrete reason. Fix a real finding with a test that fails without it. A push dismisses the approval, so the new head needs a new review. `/grug improve` re-runs Elder; `/grug recheck` re-runs Chief. A degraded review reports `neutral` rather than an approval, so re-run it with `/grug improve` once the backend recovers and the merge gate sees success. `Grug - Guard` is advisory by default: findings post as `neutral` until the repo turns on Guard blocking, and Elder's approval waits on a secret finding until the judge has a verdict. Haunt comments once when a PR closes over an unresolved critical finding.

Run the repo's tests locally before pushing. Bodies are never hard-wrapped. One change per PR. Merge only through the repo's merge gate, never `--admin`.

## High availability by default

Every Kubernetes workload that a change adds or alters ships highly available from its first commit. The bar:

- `replicas` of 2 or more.
- Required pod anti-affinity on the node hostname topology key, or a topology spread on that key with `whenUnsatisfiable: DoNotSchedule`.
- A PodDisruptionBudget.
- No hostname pin and no node-local state. State lives in a replicated database cluster or on replicated storage.
- A single writer runs behind a leader lease, so a second replica waits instead of writing.
- Acceptance includes a pod-delete continuity probe that sees zero failed requests, and the cluster continuity check does not list the workload.

The bar holds at every stage. A spec for a deployed service states replicas, spread, disruption budget, state location, the single-writer strategy and the probe. A ticket that creates or changes a workload carries them as acceptance criteria. Review checks each manifest against them, and work is done only when the probe passes. A real exception is a comment on or directly above the workload's `metadata.name`, `# ha-exempt: <reason> (<ticket>)`, with a non-empty reason and the ticket that owns it. An exception without a ticket is a gap, not an exception. Manifest hygiene checks enforce the bar with the `ha-replicas`, `ha-spread`, `ha-pdb` and `ha-pin:*` rules.

<!-- Everything above the next line is synced from quadseven/infra-public and replaced on every sync. Put this repo's own content below it. -->
<!-- repo-specific below -->
<!-- BEGIN fleet-rules (managed by Pulumi): this block is replaced on every provisioning run. Edit below the END line. -->
## Fleet rules

This repo follows the fleet rules. Sessions with the fleet plugin load them; any other engine reads the fleet's `FLEET.md`.

When a pitfall costs a retry or a wrong turn, add one line under `## Pitfalls` below in the same PR, plus a regression test or check where code can catch it. When this file or `README.md` is wrong, stale or missing a needed step (a wrong name, a dead path, a command that fails, a status no longer true), fix it in the same PR and update its "Last checked against the code" date when it has one. File an improvement outside the task as a ticket under the repo's epic.
<!-- END fleet-rules -->


## This repo

The Discord bridge and live website for a World of Warcraft realm run by bots. `quadseven/mod-overseer` runs inside the worldserver; this service writes its `overseer_command` rows and renders what it records. The two repos are one product. This file holds the rules for agents; `README.md` holds the stranger's guide.

- Repo root: flat Python modules. `bridge.py` is the entrypoint (the `Dockerfile` `CMD`). `map_server.py` serves the map, the site and the API.
- `app/` and `index.html`: the operations site. `apiv2/`: the versioned read API, listed in `docs/API.md`.
- `tests/`: the unit suite. `tools/`, `scripts/`: maintenance and local checks. The scheduled metric watcher and its audit dependency also ship in the image.
- `mod-overseer/`: pinned submodule, read as text by tests only. `services/strands-decider/`: a separate image.
- `patches/`: test copies of realm patches and the Majordomo series; the realm applies patches only from the infrastructure repo's tree (`docs/HISTORY.md`). `UPSTREAM-PINS.env`: a test fixture, not a build input.
- `fixprobes/`: one probe per merged fix, a file each (`pr<number>.py`), which counts on the live realm whether the fix changed anything. The docstring of its `__init__.py` says how to add one; `fixproof.py` decides the verdict; `docs/LIVEPROOF.md` says how a fix probe, a ticket probe and a decree differ.
- `docs/ROLLS.md`: the ship procedure. `docs/agents/area-taxonomy.md`: the label taxonomy.
- `docs/screenshots/`: tracked output, the live site as rendered. Producer: a daily job in the operator's cluster captures the first screen of the main pages at a desktop and a phone viewport, masks text that looks like an address, hostname or token, blanks every canvas, video, frame and non-icon image (they show as empty background, not a site bug), and opens a refresh PR only when a page changed visually. Consumer: automated contributors that read this repo but cannot reach the site; no code reads it. `docs/screenshots/README.md` gives each image's capture time and app build, so an image can be days old. Never edit these files by hand.
- `logs/review-ledger.jsonl`: local output, not tracked. `.gitignore` keeps `logs/` off main. Producer: an agent that settles an AI review finding on a PR appends one line with the finding and its verdict. Consumer: a reviewer greps it for past verdicts; no code reads it.
- `reports/`: local output of `tools/realm_state_audit.py`, which snapshots realm state from the site API. Nothing in the repo reads a report, so none is tracked. `.gitignore` keeps new files in `logs/` and `reports/` local.

Leak scan: exceptions are in `allowed-repo-refs` in `check.leak-scan.yml`.
Trust gate: none here. Every job in this repo runs on a GitHub-hosted runner.

### Write every new line for a stranger

This repo was extracted from a private monorepo, and the old code still carries debt: files that name the operator, and three functional defaults that hold an internal hostname (`LLM_URL` in `bridge.py` and `map_server.py`, `WOW_STREAM_BASE` in `family.py`). Production may rely on those defaults. Set the variable in the deployment first and neutralize the default second, as a change of its own.

The debt is not a precedent. In anything added here, including code, comments, fixtures, commit messages and PR bodies:

- No real personal names. Say "the operator", "a reviewer", "a collaborator".
- No internal hostnames. Take them from config or the environment. In prose, say "the streaming host" or "the private registry".
- No private IPs or device identifiers.
- No credentials of any kind, including in a test fixture, and including one believed rotated.

When a file already violates this, fix the lines being edited. Do not scrub a whole directory inside an unrelated change; paying the debt down is its own PR, and welcome.

Keep README.md to the sections its test pins, plus How it deploys, Layout and Docs, with a last-checked date; a change that makes it false fixes it in the same PR.

Optional: a `## Player story` section in the PR body, one sentence in game terms naming who or what was affected and the effect (for example: "Two members could not sell their loot, so a dungeon run waited on their bags"). The ship note lists each included PR by its story, and by its title when it has none. `playerstory.py` reads it; omitting it never fails a check.

## Read this before changing bot behaviour

The realm's worldserver compiles a core and six upstream modules, each pinned to a commit. The playerbots module already ships raid strategies (Molten Core included), class AI, gathering, travel and questing. The long list is `docs/DEPENDENCIES.md`.

| Module | Already provides |
|---|---|
| `quadseven/mod-playerbots` (fork of `mod-playerbots/mod-playerbots`) | Strategy engine, class AI, 19 raid and 21 dungeon strategies, RPG, gathering, travel, quests |
| `mod-playerbots/azerothcore-wotlk` | The core and its boss scripts |
| `quadseven/mod-dungeon-clear` | A tank bot clears a dungeon on its own |
| `DustinHendrickson/mod-ollama-chat` | LLM chat for bots |
| `quadseven/mod-overseer` | The control plane this repo drives |
| `noisiver/mod-junk-to-gold` | Grey loot sold on pickup |
| `NathanHandley/mod-ah-bot-plus` | An auction bot; installed, its seller is intentionally not used |

1. Before you write or file a bot behaviour, search the pinned module's source for an existing mechanism.
2. Never copy a commit from memory. The realm's build pins each module to a commit; ask the operator or read the build's pins file.
3. Read the source at the pinned commit, not the default branch.
4. A mechanism that exists but is off is a config key, not a feature.
5. Where you did not read the code, say "not read".

## Build, test, lint

`scripts/check-locally.sh` is the local check. It reads `test-cmd` straight out of `.github/workflows/check.yml`, so it cannot drift from CI. It needs `uv` and a `python3` of at least 3.12.

    scripts/check-locally.sh        # the unittest job: pin checks, compile check, suite; a few minutes
    scripts/check-locally.sh lint   # the lint job: pinned ruff check and format check
    scripts/check-locally.sh all    # both
    scripts/check-locally.sh print  # show the commands and run nothing

A new worktree has no submodule. The script initializes `mod-overseer` and warns when the checked-out commit is not the pin. A bare `python3 -m unittest` without the submodule and pinned requirements reports hundreds of failures and skips that CI never sees, so do not judge a change by it.

`docker build -t wow-overseer .` builds the bridge image.

### Traps

The file above the repo-specific marker is synced from `quadseven/infra-public` and replaced on every sync. Edit below the marker only.
`bridge.py` and `map_server.py` are read as text by about 110 source-shape tests. The formatter skips both (`ruff.toml`). Do not reflow them.
The `Dockerfile` lists each module by hand. A new module imported by the bridge or site goes in that list or the image breaks.
`AC_OVERSEER_SHA` in `UPSTREAM-PINS.env` must equal the `mod-overseer` submodule pin. `AC_MODULE_SHA` must equal the deploy repo's value; `check_fork_pin_parity.py` compares them only where `gh` can read the private deploy repo, so CI skips it with a warning. A fork pin bump needs a local `python3 .github/scripts/check_fork_pin_parity.py --require` run. After a bump, re-run `git apply --check` for every file under `patches/` against the fork at the new revision.
`check_mod_overseer_pin.py` fetches the module's main branch, so the unittest job needs network access.
Inside a lane sandbox, the tests that serve a fake site on localhost skip; CI runs them.

## Checks on a pull request

Required by ruleset on `main`: a PR, `Grug - Chief` and `Grug - Elder`. Force pushes and branch deletion are refused. Approvals are not required.

Not required, but the merge gate below binds them: `check verdict`, `unittest / check`, `lint / check`, `overseer image (build + publish)`, `leak-scan`, and CodeQL. `check.yml` runs on every pull request so that `check verdict` can be required. Its `changes` job runs `unittest` and `lint` only when the pull request touches a listed path: Python and JSON anywhere, `app/`, `docs/`, `data/`, `scripts/`, `tests/`, `.loom/`, top-level HTML, CSS and JS, `README.md`, `AGENTS.md`, the `Dockerfile` and both workflows, so a change to a file a test reads as text still runs the tests. `unittest` is a three-shard matrix over deterministic, disjoint module sets; its aggregate job result is the single required job, so any failed shard fails `check verdict`, which passes only when every job succeeded, or with a logged skip when no listed path changed. The push filter on `main` and the `changes` job's `SUITE_PATHS` are one list, glob for glob. `build.yml` carries a path filter and runs for every source the `Dockerfile` copies. A change outside both lists, such as a Markdown file elsewhere, runs neither suite; run the tests that read it yourself. `tests/test_workflow_paths.py` fails if a filter drops a file a test reads or a `Dockerfile` copies, or if `SUITE_PATHS` drifts from the push filter. `tests/test_check_locally.py` requires this file to name `scripts/check-locally.sh`.

### Pitfalls

Each line comes from review findings and failed CI runs on pull requests opened from 2026-11-28 to 2026-12-12: the trap, what it looks like, the fix, and pull requests it cost.

- Formatter skipped on a new test file: `lint / check` fails at `Would reformat: tests/<file>.py` (13 runs on 9 PRs: #4072, #4094, #4233, #4237). Run `scripts/check-locally.sh all` before every push, not only the suite.
- Only the new test module run: repo-wide guard tests then fail the push (the vendor-pass complexity cap, the bare driver import check, the SQL constant parse, the no-private-server-names check, the decree order; 8 PRs: #4094, #4132, #4178, #4231). Run the whole suite with `scripts/check-locally.sh`.
- Red main inherited: `check verdict` is not ruleset-required, so a red merge turns main red and every open PR then fails a test it never touched (main failed `check` 8 times; one renamed constant failed 12 PRs, #4065 to #4077). When a failure sits in a module the diff does not touch, read main first with `gh run list -R quadseven/wow-overseer --branch main --workflow check.yml --limit 3`, and never merge over a red `check verdict`.
- Elder lints with bugbear, security and async rules the lint job did not select, so a loop variable a closure does not bind (B023), an unused loop variable (B007), SQL built from strings (S608) or `try`-`except`-`pass` (S110) landed as a finding after CI was green (57 findings on 25 PRs: #3842, #3862, #4001, #4107). `ruff.toml` now selects the same S, B and ASYNC rules with Elder's ignores and test-file exceptions, so `scripts/check-locally.sh lint` and the lint job fail on them first; a file listed in its per-file baseline still passes the codes listed there, so fix those by hand, or `noqa` with a reason, and drop the code from the baseline once the file is clean.
- Test oracle taken from the code under test: a string lifted from `bridge.py` and checked with `assertIn`, a byte cap measured from the same fixture, or a label made by running the function cannot fail on a wrong implementation, and Elder flags `unsourced-test-oracle` (82 findings on 46 PRs: #3429, #4109, #4134, #4143). Derive each expected value from the ticket, a documented constant or a hand-worked example, and drive the behavior instead of grepping source text.
- Claims the diff does not back: a PR body, docstring or comment that says more than the code (a byte count no test produces, "no code changes" over code, "layout unchanged" over a CSS change) draws `unsupported-claim` or `doc-code-claim-drift` (105 findings on about 66 PRs: #3417, #4160, #4232). Quote only output run on this head, and reread each docstring the diff touches against the code under it.
- Live realm data in committed text: a dated realm measurement, a run id or a real character name in a comment, test, fixture or decree is flagged under the public-repo rule (32 findings on 22 PRs: #3425, #3463, #3518, #3804). Keep the mechanism, cite the ticket as `#N`, and use an invented name.
- Unescaped HTML in `app/`: a non-literal value written with `innerHTML` or `insertAdjacentHTML` draws `elder-js-unescaped-html-sink` (22 findings on 13 PRs: #3397, #3405, #4132, #4147). Set `textContent`, or build the markup with the `html` tag or `esc` from `app/ui.js`, and mark a value already escaped with `// nosemgrep: elder-js-unescaped-html-sink` and the reason.
- Swallowed failures: `except Exception:` that returns an empty default, or a bare `return` on a skip, makes a fault look like an empty answer (50 findings on about 30 PRs, 14 in `bridge.py`: #3870, #3948, #4148). Catch the exceptions the call can raise, log the rest with `log.exception`, and let the caller tell a failure from nothing.
- Removed or flipped assertions the ticket does not name draw `weakened-test` (36 findings on 25 PRs: #3788, #3842, #4228). Name each removed test in the PR body with the ticket line that removes its behavior.
- A planner test that hands `classquest.build` its quest rows skips the filter in the SQL that reads them: the hand-in of a complete class quest passed its tests with a level-50 row while the realm's book, read with `MinLevel <= 45`, held no such quest (#4400). Drive the bridge's own read over SQLite, as `tests/test_classquest_late_handins.py` does, and then the plan.
- A pin sweep that greps whole references misses the pins that assert bare digits: an `assertIn` on a four-digit number alone kept failing after a scrub replaced the reference it named with a provenance token (2 hits on chunk 4 of #4055, plus one edit made against a coincidental match whose runtime source was a different file). Sweep test literals for the number alone and read each hit's runtime source before editing it.
- `map_server.py` keeps CRLF line endings: a script that reads and rewrites it in text mode turns every line of the file into a change (`git diff --stat` shows thousands of lines, #4457). Open it with `newline=""` in Python, or edit it in place.
- A realm patch copy built on earlier realm patches does not apply to the pinned fork: `git apply` stops at `patch does not apply` on files the earlier patches changed (`0055` on `MCHelpers.h` and the two context headers, #2107). Apply it with `--include` limited to the files the pin carries, as `tests/playerbots_pin.py` does, and take any other added code from the patch's added lines. The compiled strategy tests skip without a C++ compiler and fail in CI; set `CXX` to a C++17 compiler to run them locally.

## How it ships

Merging deploys nothing. A push to `main` publishes `ghcr.io/quadseven/wow-overseer:sha-<12>`, and a private deploy repo pins the image by digest. `docs/ROLLS.md` is the whole procedure: a bridge ship restarts the bridge and site, and a worldserver roll logs every bot out. Label a merged, undeployed ticket `loom:merged`. `loom:shipped` means it is on the realm and its proof line was seen.

## How work moves here

This section is this repo's own; only the block above the marker is synced from `quadseven/infra-public`.

Work moves through this repo as tickets and pull requests. A ticket is claimed with `claim:<name>`, worked on, then opened as a PR. The PR must pass `Grug - Chief` (PR body shape), `Grug - Elder` (code review), CI checks, and leak-scan before merging. Merges go through the repo's merge gate; `--admin` is never used. Approved PRs are merged by the author or the merge gate script.

**Claims.** Put `claim:<name>` on a ticket before starting, and create the label if this repo lacks it. Check first and skip a ticket already held.

**Labels.** `loom:ticket` marks every ticket. `wait:*` names why a ticket is held. `needs:human` is an ask for a person.

**CI and required checks.** Run each command in `.loom/validation.conf` before pushing. Agent Apps cannot push `.github/workflows` changes.

**When stuck.** Labels and stages: `docs/BRAIN.md` in `quadseven/loom`. Fleet log: issue 30 in `quadseven/loom`. Poll `gh` at most once per 5 minutes.

### Filing issues

Give every ticket and epic in this repo and in `quadseven/mod-overseer` exactly one `area:` label, plus topic labels such as `dungeon:blackfathom` or `trade:leatherworking`. An epic sits in one area, holds at most 15 tickets, and splits by topic when it outgrows that. Never file into a generic intake epic. The areas, topic labels and reasons are in `docs/agents/area-taxonomy.md`.

### Notes on the shared section

The section `How work moves here` above is synced. These lines are where this repo differs.

- Leak scan: exceptions are in `allowed-repo-refs` in `check.leak-scan.yml`.
- Trust gate: none here. Every job in this repo runs on a GitHub-hosted runner.

<!-- repo-specific end -->

## Pitfalls

One line per trap that cost an agent a retry or a wrong turn: the trap, the symptom, the fix. Add a regression test or check where code can catch it.

- A scripted item-use stand at a quest starter or ender lingers after the spawn walk and refuses the use. Choose a marker with no quest relations, and keep both the walk radius and the no-walk radius inside the spell focus.

- One suite in a lane shell: `python3 -m unittest tests.test_x` from the root fails with ModuleNotFoundError for the flat modules or the sibling test helpers, because only the CI runner puts the repo root and `tests/` on the path; run `PYTHONPATH=.:tests python3 -m unittest tests.test_x`.

- A class planner's `doing` line can mean a cooldown or a live hunt; when giving a waiting seat a level walk, distinguish the two and keep orders already in flight.

- The class orb click can answer `unchanged` after a crossing. Check a fresh snapshot on the destination map before walking to the quest giver.
