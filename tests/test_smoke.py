"""Self-check for scripts/smoke.py's stream parsing. Run: python3 tests/test_smoke.py"""
import importlib.util
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("smoke", os.path.join(HERE, "..", "scripts", "smoke.py"))
smoke = importlib.util.module_from_spec(spec)
spec.loader.exec_module(smoke)


def ev(kind, block):
    return json.dumps({"type": kind, "message": {"content": [block]}})


STREAM = [
    json.dumps({"type": "system", "subtype": "init"}),
    ev("assistant", {"type": "tool_use", "id": "a", "name": "ToolSearch", "input": {"query": "pond"}}),
    ev("user", {"type": "tool_result", "tool_use_id": "a", "content": "found"}),
    ev("assistant", {"type": "tool_use", "id": "b", "name": "mcp__demo__count", "input": {"pond": "east"}}),
    ev("user", {"type": "tool_result", "tool_use_id": "b", "is_error": True, "content": [{"type": "text", "text": "Unknown pond east"}]}),
    ev("assistant", {"type": "tool_use", "id": "c", "name": "mcp__demo__count", "input": {"pond": "north"}}),
    ev("user", {"type": "tool_result", "tool_use_id": "c", "content": [{"type": "text", "text": "42"}]}),
    json.dumps({"type": "result", "subtype": "success", "num_turns": 4, "total_cost_usd": 0.1, "is_error": False, "result": "42 fish"}),
]

r = smoke.summarise(STREAM, "demo")
checks = {
    "server calls": (r["server_calls"], 2),
    "server errors": (r["server_errors"], 1),
    "to first success": (r["server_calls_to_first_success"], 2),
    "tool searches": (r["tool_searches"], 1),
    "error text": (r["calls"][1]["text"], "Unknown pond east"),
    "turns": (r["turns"], 4),
    "answer": (r["answer"], "42 fish"),
    "client ok": (r["client_error"], False),
}
bad = {k: v for k, v in checks.items() if v[0] != v[1]}
for k, (got, want) in bad.items():
    print(f"FAIL {k}: got {got!r}, want {want!r}")
print("ok" if not bad else f"{len(bad)} failed")
sys.exit(1 if bad else 0)
