"""Shared test fixtures."""
from __future__ import annotations

import os

# Ensure tests don't accidentally hit a real DB/LLM.
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
os.environ.setdefault("OPENAI_API_KEY", "test")
os.environ.setdefault("ANTHROPIC_API_KEY", "test")
os.environ.setdefault("RESEND_API_KEY", "")
