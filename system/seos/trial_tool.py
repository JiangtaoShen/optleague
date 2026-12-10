"""The generators' only tool besides file access: an MCP server that passes trial requests to the round loop.

It holds no rights of its own: it writes the request into a spool folder the agent cannot see and waits for the
answer. What may run is decided in trial.py. Standard library only.
"""
import json
import os
import pathlib
import sys
import threading
import time

TOOL = {
    "name": "trial",
    "description": "Test drafts on the cluster before you submit them. Each entry plays the other side's previous entries "
                   "of its class on fresh instances. Returns gaps, run times and errors. Takes about 1 to 3 minutes.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "entries": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                        "description": "folder names under outbox/ (card.yaml and the code must exist), or full IDs from "
                                       "your own library, e.g. to compare a draft with its parent"},
            "opponents": {"type": "array", "items": {"type": "string"},
                          "description": "optional: full IDs from inbox/opponent/; default: all of the same class"}},
        "required": ["entries"]}}
OUT = threading.Lock()


def reply(msg_id, **body):
    with OUT:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, **body}) + "\n")
        sys.stdout.flush()


def call(spool, number, msg):
    tmp, answer = spool / f"{number}.tmp", spool / f"{number}.answer"
    tmp.write_text(json.dumps(msg["params"].get("arguments") or {}), encoding="utf-8")
    os.replace(tmp, spool / f"{number}.request")
    while not answer.exists():
        time.sleep(0.3)
    reply(msg["id"], result={"content": [{"type": "text", "text": answer.read_text(encoding="utf-8")}]})


def main(spool):
    number = 0
    for line in sys.stdin:
        if not line.strip():
            continue
        msg = json.loads(line)
        method = msg.get("method")
        if "id" not in msg:                                      # a notification
            continue
        if method == "initialize":
            reply(msg["id"], result={"protocolVersion": msg["params"].get("protocolVersion", "2025-06-18"),
                                     "capabilities": {"tools": {}}, "serverInfo": {"name": "lab", "version": "1"}})
        elif method == "tools/list":
            reply(msg["id"], result={"tools": [TOOL]})
        elif method == "tools/call" and msg["params"].get("name") == "trial":
            number += 1
            threading.Thread(target=call, args=(spool, number, msg), daemon=True).start()
        elif method == "ping":
            reply(msg["id"], result={})
        else:
            reply(msg["id"], error={"code": -32601, "message": "not supported"})


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]))
