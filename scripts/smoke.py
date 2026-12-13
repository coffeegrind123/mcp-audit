#!/usr/bin/env python3
"""Run one real task through Claude Code against an MCP server and report how it went.

mcpgrade's --eval calls the model API with the full tool list. Claude Code does not:
with tool search on (its default) the model starts with only the server instructions
and bare tool names, and loads descriptions through ToolSearch. This runs the real
client, so it measures what users get:

  - the call sequence (ToolSearch included), each marked ok / ERR
  - server calls until the first success, and errors along the way
  - turns and cost, and the final answer

Usage:
  python3 smoke.py --server <name> "<task>"            # server from ~/.claude.json
  python3 smoke.py --mcp-config cfg.json --server <name> "<task>"
  [--tool-search off] [--timeout 300] [--json]

The server's tools are pre-approved (--allowedTools mcp__<name>) so the run is not
blocked on a prompt: they REALLY run. Each run costs real model usage (cents to tens
of cents). It runs in an empty temporary directory so no project CLAUDE.md leaks in;
user-level settings and hooks still apply, as they do for the user.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

SHOWN_TEXT_CHARS = 300
SHOWN_ERROR_CHARS = 160


def server_config(name, config_path):
    if config_path:
        with open(config_path, encoding="utf-8") as fh:
            servers = json.load(fh).get("mcpServers", {})
    else:
        with open(os.path.expanduser("~/.claude.json"), encoding="utf-8") as fh:
            data = json.load(fh)
        servers = dict(data.get("mcpServers") or {})
        for project in (data.get("projects") or {}).values():
            for k, v in (project.get("mcpServers") or {}).items():
                servers.setdefault(k, v)
    if name not in servers:
        raise SystemExit(f"no server {name!r} in {config_path or '~/.claude.json'}; have: {', '.join(sorted(servers)) or 'none'}")
    return {"mcpServers": {name: servers[name]}}


def text_of(content):
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(c.get("text", "") for c in content if isinstance(c, dict))
    return ""


def summarise(lines, server):
    prefix = f"mcp__{server}__"
    names, calls, result = {}, [], {}
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if e.get("type") == "result":
            result = e
            continue
        content = (e.get("message") or {}).get("content")
        if not isinstance(content, list):
            continue
        for b in content:
            if b.get("type") == "tool_use":
                names[b["id"]] = (b["name"], b.get("input"))
            elif b.get("type") == "tool_result" and b.get("tool_use_id") in names:
                name, args = names[b["tool_use_id"]]
                calls.append({
                    "tool": name[len(prefix):] if name.startswith(prefix) else name,
                    "server": name.startswith(prefix),
                    "error": bool(b.get("is_error")),
                    "args": json.dumps(args)[:SHOWN_ERROR_CHARS],
                    "text": " ".join(text_of(b.get("content")).split())[:SHOWN_ERROR_CHARS],
                })
    server_calls = [c for c in calls if c["server"]]
    first_ok = next((i + 1 for i, c in enumerate(server_calls) if not c["error"]), None)
    return {
        "calls": calls,
        "server_calls": len(server_calls),
        "server_errors": sum(c["error"] for c in server_calls),
        "tool_searches": sum(c["tool"] == "ToolSearch" for c in calls),
        "server_calls_to_first_success": first_ok,
        "turns": result.get("num_turns"),
        "cost_usd": result.get("total_cost_usd"),
        "answer": (result.get("result") or "")[:SHOWN_TEXT_CHARS],
        "client_error": result.get("is_error", True) if result else True,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("task", help="a real task a user would give, in their words")
    ap.add_argument("--server", required=True, help="server name (mcp__<server>__tool)")
    ap.add_argument("--mcp-config", help="MCP config file holding the server; default ~/.claude.json")
    ap.add_argument("--tool-search", choices=["on", "off"], default="on", help="on = Claude Code's default (deferred tools)")
    ap.add_argument("--timeout", type=int, default=300, help="seconds before the run is killed")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    with tempfile.TemporaryDirectory() as work:
        cfg = os.path.join(work, "mcp.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump(server_config(a.server, a.mcp_config), fh)
        env = dict(os.environ)
        if a.tool_search == "off":
            env["ENABLE_TOOL_SEARCH"] = "false"
        argv = ["claude", "-p", "--strict-mcp-config", "--mcp-config", cfg, "--allowedTools", f"mcp__{a.server}",
                "--output-format", "stream-json", "--verbose", "--", a.task]
        try:
            run = subprocess.run(argv, cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=a.timeout)
        except subprocess.TimeoutExpired:
            raise SystemExit(f"claude did not finish within {a.timeout}s")

    report = summarise(run.stdout.splitlines(), a.server)
    report["tool_search"] = a.tool_search
    if a.json:
        print(json.dumps(report, indent=1))
        return 0
    if report["client_error"] and not report["calls"]:
        print(f"claude failed (exit {run.returncode}): {run.stderr.strip()[:400] or run.stdout.strip()[:400]}")
        return 1
    for i, c in enumerate(report["calls"], 1):
        mark = "ERR" if c["error"] else "ok "
        print(f"{i:2}. {mark} {c['tool']:28} {c['args']}")
        if c["error"]:
            print(f"        -> {c['text']}")
    print(f"\nserver calls {report['server_calls']}, errors {report['server_errors']}, "
          f"to first success {report['server_calls_to_first_success']}, ToolSearch {report['tool_searches']}, "
          f"turns {report['turns']}, cost ${report['cost_usd'] or 0:.2f} (tool search {a.tool_search})")
    print(f"answer: {report['answer']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
