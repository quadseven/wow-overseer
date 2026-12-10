# Public-safety scrub plan (quadseven/wow-overseer#4055)

This file records the plan for removing private tracker references from this repo. The first chunk's commit deletes it, so it never lands on main.

Scan basis: the full-tree leak scanner on main reports 2,039 cross-repo issue-reference hits in 315 files. Bare `#N` references and the stray-mention and server-hostname findings are out of scope here.

Chunk order: (1) three dungeon source modules and two docs files, five hits; (2) the remaining small source and docs files by area; (3) the test files; (4) the largest files last, one per chunk.

Replacement rule: neutral wording such as "tracked privately" in place of the reference, keeping the sentence intact. No hashes, because short hashes of small issue numbers can be reversed.

Validation per chunk: re-run the full-tree scanner and confirm the touched files are clean; run scripts/check-locally.sh (unittest and lint) before marking ready.
