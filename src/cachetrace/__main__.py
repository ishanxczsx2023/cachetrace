"""Enable `python -m cachetrace` execution."""

from __future__ import annotations

import sys

from cachetrace.cli import main

if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
