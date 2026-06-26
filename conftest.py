"""Repo-root pytest configuration.

Makes ``app`` importable when pytest is invoked from the project root.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Defaults so the test suite is hermetic.
os.environ.setdefault("LLM_PROVIDER", "openai")
os.environ.setdefault("OPENAI_API_KEY", "test-key-not-used")
os.environ.setdefault("LOG_LEVEL", "WARNING")