"""Run the test suite with ``python test.py`` for compatibility."""

from __future__ import annotations

import sys

import pytest

if __name__ == "__main__":
    sys.exit(pytest.main(["tests", "-q"]))
