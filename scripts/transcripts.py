#!/usr/bin/env python3
"""Mine Claude Code session transcripts for one MCP server's friction.

Static grading sees the catalog; transcripts show what models actually did with it.
Reads ~/.claude/projects/**/*.jsonl (subagent transcripts included), pairs every
tool_use of mcp__<server>__* with its tool_result, and reports per tool:

  calls / errors      how often a call failed
  repeated            an error immediately followed by the same tool failing with the
                      same message: the model did not self-correct from the error
  corrected           an error followed by a success of the same tool
  rejected            calls the client refused (user declined, permission or hook):
                      not counted as calls or errors
  unknown_name        errors that say a name/value does not exist, and whether they
                      suggest one ("did you mean", "valid", "expected one of")

Each pattern points at a fix class in SKILL.md step 5. Usage:

  python3 transcripts.py <server> [--days 30] [--root ~/.claude/projects] [--json]

<server> is the name in the client config (the middle part of mcp__<server>__tool).
Transcripts stay local; nothing is sent anywhere.
"""
import argparse
import collections
import concurrent.futures
import json
import os
import re
import sys
import time

# Transcripts often sit on a slow network or 9p mount: each file read is mostly
# latency, so read several at once.
READ_WORKERS = 8
SHOWN_ERROR_CHARS = 160
SHOWN_EXAMPLES = 3

UNKNOWN = re.compile(r"\b(unknown|not found|no such|does not exist|doesn't exist|unrecognized|invalid (option|value|choice))\b", re.I)
# The client refused the call (the user declined, or a permission rule or hook blocked it):
# the server never saw it, so it is not the server's friction.
REJECTED = re.compile(r"^(The user doesn't want to proceed|Permission to use .{0,80} (has been|was) denied|.{0,40}hook.{0,40}(blocked|denied))", re.I)
SUGGESTS = re.compile(r"did you mean|expected one of|valid (values|options|choices)?\s*(are|:)|one of\b|available\b", re.I)


def result_text(block):
    content = block.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""


def norm(text):
    return re.sub(r"\s+", " ", text).strip()[:SHOWN_ERROR_CHARS]


def events(path, prefix):
    """(tool, args, is_error, text) for each of the server's calls, in transcript order."""
    pending = {}
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            data = fh.read()
    except OSError:
        return out
    if prefix not in data:
        return out
    for line in data.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        message = entry.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and str(block.get("name", "")).startswith(prefix):
                pending[block.get("id")] = (block["name"][len(prefix):], block.get("input"))
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in pending:
                tool, args = pending.pop(block["tool_use_id"])
                out.append((tool, args, bool(block.get("is_error")), result_text(block)))
    return out


def transcripts(root, days):
    cutoff = time.time() - days * 86400
    for dirpath, _, files in os.walk(root):
        for name in files:
            if not name.endswith(".jsonl"):
                continue
            path = os.path.join(dirpath, name)
            try:
                if os.path.getmtime(path) >= cutoff:
                    yield path
            except OSError:
                continue


def analyse(sessions):
    stats = collections.defaultdict(lambda: collections.Counter())
    examples = collections.defaultdict(list)
    for evs in sessions:
        last = {}
        for tool, args, is_error, text in evs:
            s = stats[tool]
            if is_error and REJECTED.search(text.strip()):
                s["rejected"] += 1
                continue
            s["calls"] += 1
            prev = last.get(tool)
            if is_error:
                s["errors"] += 1
                msg = norm(text)
                if prev and prev[0] and prev[1] == msg:
                    s["repeated"] += 1
                if UNKNOWN.search(text):
                    s["unknown_name"] += 1
                    if SUGGESTS.search(text):
                        s["unknown_with_suggestion"] += 1
                if len(examples[tool]) < SHOWN_EXAMPLES and msg not in [e["error"] for e in examples[tool]]:
                    examples[tool].append({"error": msg, "args": json.dumps(args)[:SHOWN_ERROR_CHARS]})
                last[tool] = (True, msg)
            else:
                if prev and prev[0]:
                    s["corrected"] += 1
                last[tool] = (False, "")
    return stats, examples


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("server", help="server name as in mcp__<server>__tool")
    ap.add_argument("--days", type=int, default=30, help="only transcripts modified in the last N days (default 30)")
    ap.add_argument("--root", default=os.path.expanduser("~/.claude/projects"), help="transcript root")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    a = ap.parse_args()

    prefix = f"mcp__{a.server}__"
    paths = list(transcripts(a.root, a.days))
    with concurrent.futures.ThreadPoolExecutor(READ_WORKERS) as pool:
        sessions = [e for e in pool.map(lambda p: events(p, prefix), paths) if e]
    stats, examples = analyse(sessions)

    report = {
        "server": a.server, "days": a.days, "transcripts_read": len(paths), "sessions_using_server": len(sessions),
        "tools": {t: dict(c, examples=examples[t]) for t, c in sorted(stats.items(), key=lambda kv: -kv[1]["errors"])},
    }
    if a.json:
        print(json.dumps(report, indent=1))
        return
    print(f"{a.server}: {len(sessions)} sessions of {len(paths)} transcripts (last {a.days} days)")
    if not sessions:
        print("no calls found: check the server name (mcp__<server>__) and --days")
        return
    print(f"{'tool':32} {'calls':>6} {'errors':>6} {'repeat':>6} {'fixed':>6} {'unknown':>8} {'w/hint':>6} {'refused':>7}")
    for tool, c in report["tools"].items():
        print(f"{tool[:32]:32} {c.get('calls', 0):6} {c.get('errors', 0):6} {c.get('repeated', 0):6} "
              f"{c.get('corrected', 0):6} {c.get('unknown_name', 0):8} {c.get('unknown_with_suggestion', 0):6} {c.get('rejected', 0):7}")
    for tool, c in report["tools"].items():
        for e in c["examples"]:
            print(f"  {tool}: {e['error']}\n    args: {e['args']}")


if __name__ == "__main__":
    sys.exit(main())
