"""Compatibility entry point.

The project initializer used to live in ``setup.py``. It is now
``setup_project.py``; this wrapper keeps the old command working.
"""

from setup_project import setup

if __name__ == "__main__":
    setup()
