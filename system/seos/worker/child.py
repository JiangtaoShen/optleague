"""Runs inside the sandbox: loads one untrusted file and talks to the host over pipes.

Nothing here is trusted by the host. Every message it sends is validated outside the sandbox.
"""
import importlib.util
import json
import os
import struct
import sys
import traceback


def main():
    inp, out = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb")
    null = os.open(os.devnull, os.O_RDWR)
    os.dup2(null, 0)
    os.dup2(2, 1)                              # user print() goes to stderr, not the protocol

    import numpy as np

    def plain(o):
        if isinstance(o, np.ndarray):
            return o.tolist()
        if isinstance(o, np.generic):
            return o.item()
        raise TypeError(f"cannot send {type(o).__name__}")

    def send(msg):
        b = json.dumps(msg, default=plain).encode()
        out.write(struct.pack(">I", len(b)) + b)
        out.flush()

    def recv():
        head = inp.read(4)
        if len(head) < 4:
            raise SystemExit
        return json.loads(inp.read(struct.unpack(">I", head)[0]))

    try:
        spec = importlib.util.spec_from_file_location("entry", sys.argv[1])
        mod = importlib.util.module_from_spec(spec)
        sys.modules["entry"] = mod
        spec.loader.exec_module(mod)
        send({"type": "ready"})
        job = recv()
        kind = job["kind"]
        if kind == "generate":
            send({"type": "instance", "value": mod.generate(job["seed"])})
        elif kind == "solve":
            res = mod.solve(job["instance"], job["budget_s"], job["seed"],
                            lambda s: send({"type": "solution", "value": s}))
            send({"type": "solution", "value": res})
        elif kind == "online":
            packer, residuals, n = mod.Packer(job["capacity"], job["seed"]), np.zeros(1024), 0
            while True:
                item = recv()["item"]
                if item is None:
                    break
                view = residuals[:n].copy()
                b = int(packer.place(item, view))
                if b < 0:
                    if n == len(residuals):
                        residuals = np.concatenate([residuals, np.zeros(n)])
                    residuals[n] = job["capacity"] - item
                    n += 1
                elif b < n:
                    residuals[b] -= item
                send({"type": "bin", "value": b})
        elif kind == "blackbox":
            def f(x):
                x = np.asarray(x, dtype=float)
                send({"type": "x", "value": np.atleast_2d(x).tolist()})
                y = recv()["y"]
                return np.asarray(y) if x.ndim == 2 else y[0]
            mod.optimize(f, job["dim"], job["lb"], job["ub"], job["budget"], job["seed"])
        send({"type": "done"})
    except SystemExit:
        pass
    except BaseException:
        send({"type": "error", "value": traceback.format_exc(limit=-4)[-1500:]})


main()
