"""`python3 -m fixprobes 1234 "YYYY-MM-DD HH:MM"`: a probe's two counts over the
window before its fix, as SQL to run."""

import sys

import fixproof
from fixprobes import PROBES

if __name__ == "__main__":
    sys.exit(fixproof.main(PROBES))
