#!/usr/bin/env python3
"""Direct command for skf.measurements; see --help."""

import _bootstrap  # Make the source package available when running from a checkout.
from skf.measurements import main

if __name__ == "__main__":
    raise SystemExit(main())
