"""The agents' only tools besides file access: an MCP server that passes requests to the round loop. Generators get
`trial` and `bench`, the Meta-Agent gets `experiment`.

It holds no rights of its own: it writes the request into a spool folder the agent cannot see and waits for the
answer. What may run is decided in trial.py. Standard library only.
"""
import json
import os
import pathlib
import sys
import threading
import time

TRIAL = {
    "name": "trial",
    "description": "Test drafts on the cluster before you submit them. Each entry plays the other side's latest entries "
                   "of its type on fresh instances; a draft that defines a new type plays its own simple.py, measured against its solver.py. Returns gaps, run times and errors. Takes about 1 to 3 minutes.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "entries": {"type": "array", "items": {"type": "string"}, "minItems": 1,
                        "description": "folder names under outbox/ (card.yaml and the code must exist), or full IDs from "
                                       "your own library, e.g. to compare a draft with its parent"},
            "opponents": {"type": "array", "items": {"type": "string"},
                          "description": "optional: full IDs of entries of the other side; default: those in inbox/opponent/ of the same type, "
                                         "or else the latest of that type"}},
        "required": ["entries"]}}
EXPERIMENT = {
    "name": "experiment",
    "description": "Play a match of your own choice between entries of the two libraries, on fresh instances: every named problem "
                   "against every named algorithm of the same type. Not counted as scores. Returns gaps per pair and the mean "
                   "of each algorithm. Takes about 1 to 4 minutes.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "question": {"type": "string", "description": "what you want to find out, in one sentence; it is kept with the result"},
            "problems": {"type": "array", "items": {"type": "string"}, "minItems": 1, "description": "full IDs of problems"},
            "algorithms": {"type": "array", "items": {"type": "string"}, "minItems": 1, "description": "full IDs of algorithms"},
            "instances": {"type": "integer", "minimum": 1, "description": "instances per problem; default 2"}},
        "required": ["question", "problems", "algorithms"]}}
BENCH = {
    "name": "bench",
    "description": "Run a script of yours on the cluster, in the sandbox the entries run in: one core, the same imports, and your "
                   "modules in kb/. The script must define main(); you get what main() returns and the last of what it prints. "
                   "Nothing it computes is kept. Takes about 1 to 3 minutes.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "script": {"type": "string", "description": "path of a .py file under kb/ or outbox/, e.g. kb/bench/compare_moves.py"}},
        "required": ["script"]}}
TOOLS = {t["name"]: t for t in (TRIAL, EXPERIMENT, BENCH)}
OUT = threading.Lock()


def reply(msg_id, **body):
    with OUT:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, **body}) + "\n")
        sys.stdout.flush()


def call(spool, number, msg):
    tmp, answer = spool / f"{number}.tmp", spool / f"{number}.answer"
    tmp.write_text(json.dumps({"tool": msg["params"]["name"], "arguments": msg["params"].get("arguments") or {}}), encoding="utf-8")
    os.replace(tmp, spool / f"{number}.request")
    while not answer.exists():
        time.sleep(0.3)
    reply(msg["id"], result={"content": [{"type": "text", "text": answer.read_text(encoding="utf-8")}]})


def main(spool, names):
    number, names = 0, names.split(",")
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
            reply(msg["id"], result={"tools": [TOOLS[n] for n in names]})
        elif method == "tools/call" and msg["params"].get("name") in names:
            number += 1
            threading.Thread(target=call, args=(spool, number, msg), daemon=True).start()
        elif method == "ping":
            reply(msg["id"], result={})
        else:
            reply(msg["id"], error={"code": -32601, "message": "not supported"})


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]), sys.argv[2])
