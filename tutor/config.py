"""Puts `scripts/` on sys.path.

The tutor imports the SRS scripts directly (topic, evidence, …) rather than
shelling out to them, which needs `scripts/`
importable as top-level modules. Keep that import-time side effect in this one
place.
"""

import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS_DIR = os.path.join(PROJECT_ROOT, "scripts")

if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)
