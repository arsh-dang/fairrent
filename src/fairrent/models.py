"""Shared vocabulary used by more than one layer (tools input, agent state). One definition each,
so a change such as a new dwelling category is made in one place."""

from __future__ import annotations

from typing import Literal

Dwelling = Literal["house", "unit", "other"]
State = Literal["NSW", "VIC"]
