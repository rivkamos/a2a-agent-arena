"""The arena types a lecturer can open."""
import json, pathlib
from .career import CareerArena
from .engine import Arena

CLASSES = {"market": Arena, "career": CareerArena}
SCENARIOS = {k: json.loads((pathlib.Path(__file__).parent.parent / "scenarios" / f"{k}.json").read_text(encoding="utf-8")) for k in CLASSES}


def arena_of(state): return CLASSES[state["scenario"]["kind"]](state)
