#!/usr/bin/env python3
"""One pass/fail answer for check.yml: the `check verdict` job.

check.yml runs on every pull request so that one of its checks can be
required: a required check whose workflow never starts sits at "expected"
and blocks every pull request outside a path filter. The `changes` job
decides whether a pull request touched a path the suites cover, and
`unittest` and `lint` run only when it did. This verdict runs always and
passes only when every job reached `success`. `cancelled`, `skipped` and
`failure` are not passes. The one exception is a pull request that touched
none of the listed paths: `changes` says so, the suites skip by design, and
the verdict passes with a logged skip.

Fails closed: a `changes` job that did not succeed, an output that is not
`true` or `false`, or a job missing from `needs` fails the verdict.

Inputs come from the environment:
  NEEDS_JSON  `${{ toJSON(needs) }}` from the verdict job

Stdlib only: the job installs nothing.
"""

from __future__ import annotations

import json
import os
import sys

CHANGES = "changes"
OUTPUT = "suites"
SUITES = ("unittest", "lint")


def verdict(needs: dict) -> tuple[bool, list[str]]:
    """Return (passed, lines). `lines` explains the verdict for the log."""
    changes = needs.get(CHANGES)
    if changes is None:
        return False, [f"job '{CHANGES}' is missing from needs: failing closed"]
    if changes.get("result") != "success":
        return False, [
            f"job '{CHANGES}' result={changes.get('result')!r}: the changed "
            "paths could not be classified, failing closed"
        ]
    relevant = (changes.get("outputs") or {}).get(OUTPUT)
    if relevant == "false":
        return True, ["no listed path changed: unittest and lint skipped by design"]
    if relevant != "true":
        return False, [
            f"job '{CHANGES}' output {OUTPUT}={relevant!r} is not true/false: "
            "failing closed"
        ]

    passed = True
    lines = []
    for name in SUITES:
        job = needs.get(name)
        if job is None:
            passed = False
            lines.append(f"FAIL {name}: missing from needs, failing closed")
            continue
        result = job.get("result")
        if result == "success":
            lines.append(f"ok   {name}: success")
        else:
            passed = False
            lines.append(
                f"FAIL {name}: {result} (a cancelled or skipped job is not a pass)"
            )
    return passed, lines


def main() -> int:
    try:
        needs = json.loads(os.environ["NEEDS_JSON"])
    except (KeyError, json.JSONDecodeError) as exc:
        print(f"::error::cannot read NEEDS_JSON ({exc}): failing closed")
        return 1
    if not isinstance(needs, dict):
        print("::error::NEEDS_JSON is not an object: failing closed")
        return 1
    passed, lines = verdict(needs)
    for line in lines:
        print(line)
    if not passed:
        print("::error::check verdict: not every job reached success")
        return 1
    print("check verdict: pass")
    return 0


if __name__ == "__main__":
    sys.exit(main())
