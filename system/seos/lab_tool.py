"""The agents' only tools besides file access: an MCP server that passes requests to the round loop. Generators get
`trial`, `pick` and `bench`; the Meta-Agent gets none.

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
    "description": "Evaluates a draft on the cluster and compares its number with that of your best version. The version is kept, "
                   "so that you can pick it as a parent later. An algorithm runs on the "
                   "trial instances of the problems in your metric, beside the best algorithm of each so far. A problem is played by the "
                   "algorithms in your metric and, for minutes, by its own solver.py; a draft that defines a new type by its simple.py. "
                   "A round has the number of trials your task names, one after the other. One that is refused or lost does not count. Takes 1 to 3 "
                   "minutes for algorithms, about 4 for problems.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "entry": {"type": "string", "description": "folder name under outbox/ (card.yaml and the code must exist)"},
            "change": {"type": "string",
                       "description": "in English, 1-3 sentences: what the draft starts from, the cause of the gap you address, and "
                                      "what you did for it"},
            "parent": {"type": "integer", "description": "the number of the trial of this round whose version the draft was made from; "
                                                         "0 if from none of them"}},
        "required": ["entry", "change", "parent"]}}
PICK = {
    "name": "pick",
    "description": "Puts the version of an earlier trial of this round back in outbox/, with the modules of kb/ it imports, so that you "
                   "can make the next version from it. Without it you go on from the version you tried last.",
    "inputSchema": {
        "type": "object",
        "properties": {"trial": {"type": "integer", "description": "the number of the trial"}},
        "required": ["trial"]}}
BENCH = {
    "name": "bench",
    "description": "Run a script of yours on the cluster, in the sandbox the entries run in: one core, the same imports, and your "
                   "modules in kb/. The script must define main(); you get what main() returns and the last of what it prints. "
                   "Nothing it computes is kept. Takes about 1 to 3 minutes.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "script": {"type": "string", "description": "path of a .py file under kb/ or outbox/, e.g. kb/lib/test_moves.py"}},
        "required": ["script"]}}
TOOLS = {t["name"]: t for t in (TRIAL, PICK, BENCH)}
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
