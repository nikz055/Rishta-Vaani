"""python -m rishta.rules [lang ...]: list the rule entries to review first."""

import sys

from rishta.rules.check import print_review

print_review(sys.argv[1:])
