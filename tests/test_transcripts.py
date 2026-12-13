"""Self-check for scripts/transcripts.py on a synthetic transcript. Run: python3 tests/test_transcripts.py"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "scripts", "transcripts.py")


def use(i, tool, args):
    return {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "tool_use", "id": f"t{i}", "name": f"mcp__demo__{tool}", "input": args}]}}


def result(i, text, is_error=False):
    return {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{i}", "is_error": is_error, "content": [{"type": "text", "text": text}]}]}}


LINES = [
    use(1, "run", {"timeout": 130}), result(1, "timeout must be between 1 and 115, got 130.", True),
    use(2, "run", {"timeout": 130}), result(2, "timeout must be between 1 and 115, got 130.", True),
    use(3, "run", {"timeout": 100}), result(3, "ok"),
    use(4, "open", {"name": "reprot"}), result(4, "Unknown report: reprot", True),
    use(5, "open", {"name": "reprot"}), result(5, "Unknown report: reprot. Did you mean 'report'?", True),
    use(6, "open", {"name": "x"}), result(6, "The user doesn't want to proceed with this tool use. The tool use was rejected.", True),
    {"type": "attachment", "attachment": {"names": ["mcp__demo__run"]}},
    use(7, "other_server_tool", {}),
]


def main():
    with tempfile.TemporaryDirectory() as root:
        os.makedirs(os.path.join(root, "proj", "sess", "subagents"))
        with open(os.path.join(root, "proj", "sess", "subagents", "a.jsonl"), "w") as fh:
            fh.write("\n".join(json.dumps(x) for x in LINES) + "\nnot json\n")
        out = subprocess.run([sys.executable, "-I", SCRIPT, "demo", "--root", root, "--json"], capture_output=True, text=True, check=True)
    tools = json.loads(out.stdout)["tools"]
    run, opn = tools["run"], tools["open"]
    checks = {
        "run calls": (run["calls"], 3),
        "run errors": (run["errors"], 2),
        "run repeated": (run["repeated"], 1),
        "run corrected": (run["corrected"], 1),
        "open errors (rejection excluded)": (opn["errors"], 2),
        "open rejected": (opn.get("rejected", 0), 1),
        "open unknown": (opn["unknown_name"], 2),
        "open unknown with suggestion": (opn["unknown_with_suggestion"], 1),
    }
    bad = {k: v for k, v in checks.items() if v[0] != v[1]}
    for k, (got, want) in bad.items():
        print(f"FAIL {k}: got {got}, want {want}")
    print("ok" if not bad else f"{len(bad)} failed")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
