#!/usr/bin/env python3
"""Direct command for skf.reports.server; see --help."""

import _bootstrap  # Make the source package available when running from a checkout.
from skf.reports.server import main

if __name__ == "__main__":
    raise SystemExit(main())
