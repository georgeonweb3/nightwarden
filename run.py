#!/usr/bin/env python3
"""Run NightWarden: python3 run.py

No install, no keys, no network. Standard library only.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "src"))

from nightwarden.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
