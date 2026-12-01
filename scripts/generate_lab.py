#!/usr/bin/env python3
"""Direct command for skf.generator.gen_lab; see --help."""

import _bootstrap  # Make the source package available when running from a checkout.
from skf.generator.gen_lab import main

if __name__ == "__main__":
    raise SystemExit(main())
