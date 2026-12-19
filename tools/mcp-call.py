#!/usr/bin/env python3
"""MCP-Call gegen den lokalen HA-Test-Server (Docker, Port 8124).

Nutzung:
  mcp-call.py <tool_name> [args_json]
Beispiel:
  mcp-call.py config__get_config_entries '{"domain": "pixcharge"}'
  mcp-call.py homeassistant__GetLiveContext
Token kommt aus ~/.config/pixcharge-deploy/env (HA_TEST_TOKEN).
"""
import json, os, sys, urllib.request

BASE = os.environ.get("HA_TEST_BASE", "http://127.0.0.1:8124")
env_file = os.path.expanduser("~/.config/pixcharge-deploy/env")
token = None
if os.path.exists(env_file):
    for line in open(env_file):
        if "HA_TEST_TOKEN" in line and "=" in line:
            token = line.split("=", 1)[1].strip().strip('"').strip("'")
if not token:
    sys.exit("HA_TEST_TOKEN nicht in ~/.config/pixcharge-deploy/env gefunden")

def call(method, params):
    req = urllib.request.Request(
        BASE + "/api/mcp",
        data=json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode(),
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": "Bearer " + token,
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read().decode()
    payloads = [l[5:].strip() for l in raw.splitlines() if l.startswith("data:")]
    if not payloads:
        payloads = [raw]
    for p in payloads:
        try:
            return json.loads(p)
        except Exception:
            continue
    return {"raw": raw[:500]}

def main():
    tool = sys.argv[1] if len(sys.argv) > 1 else "tools/list"
    if tool == "tools/list":
        res = call("tools/list", {})
        tools = [t["name"] for t in res.get("result", {}).get("tools", [])]
        print(json.dumps(sorted(tools), indent=1, ensure_ascii=False))
        return
    args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    res = call("tools/call", {"name": tool, "arguments": args})
    if "error" in res:
        print("MCP-ERROR:", json.dumps(res["error"], ensure_ascii=False))
        return
    content = res.get("result", {}).get("content", [])
    for c in content:
        print(c.get("text", json.dumps(c, ensure_ascii=False)))

if __name__ == "__main__":
    main()
