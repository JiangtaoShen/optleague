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

    def tell_compiling():
        """Tells the host, whenever numba has compiled something from now on, how long it has compiled so far."""
        from numba.core import event

        class Clock(event.TimingListener):
            def on_end(self, e):
                super().on_end(e)
                if self._depth == 0:
                    send({"type": "compiled", "value": self.duration})
        event.register("numba:compile", Clock())

    try:
        own = os.path.join(os.path.dirname(sys.argv[1]), "modules")
        if os.path.isdir(own):                         # the entry's own modules, copied from its side's kb/
            sys.path.insert(0, own)
        spec = importlib.util.spec_from_file_location("entry", sys.argv[1])
        mod = importlib.util.module_from_spec(spec)
        sys.modules["entry"] = mod
        spec.loader.exec_module(mod)
        send({"type": "ready"})
        job = recv()
        if job["kind"] == "applies":           # asked before an algorithm runs; without applies() it takes every instance
            send({"type": "applies", "value": mod.applies(job["instance"]) if hasattr(mod, "applies") else True})
            job = recv()
        kind = job["kind"]
        if kind == "generate":
            send({"type": "instance", "value": mod.generate(job["seed"])})
        elif kind == "solve":
            if "numba" in sys.modules:
                tell_compiling()
            res = mod.solve(job["instance"], job["budget_s"], job["seed"],
                            lambda s: send({"type": "report", "value": s}))
            send({"type": "result", "value": res})
        elif kind == "bench":                  # a script an agent runs for itself
            sys.stdout.flush()
            sys.stdout.reconfigure(line_buffering=True)  # what it printed must be there even if it is stopped
            send({"type": "value", "value": mod.main()})
        elif kind == "rules":                  # of a problem type
            mod.check_instance(job["instance"])
            send({"type": "checked"})
            while True:
                solution = recv()["solution"]
                try:
                    send({"type": "value", "value": mod.evaluate(job["instance"], solution)})
                except Exception as e:
                    send({"type": "invalid", "value": f"{type(e).__name__}: {e}"[:500]})
        send({"type": "done"})
    except SystemExit:
        pass
    except BaseException:
        send({"type": "error", "value": traceback.format_exc(limit=-4)[-1500:]})


main()
