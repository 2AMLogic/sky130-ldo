"""Read-only timing probe: same klt pex run, logging graph size and solve time."""
import faulthandler
import sys
import time

import klayout_tools.extract_parasitics as ep
import klayout_tools.extract_resistance_graph as eg
from klayout_tools.cli import main

T0 = time.time()
LOG = open("/tmp/probe1033.trace", "a")
faulthandler.dump_traceback_later(60, repeat=True, file=LOG)


def log(*a):
    print(f"[{time.time() - T0:8.1f}s]", *a, file=LOG, flush=True)


_al = eg._GraphBuilder.add_landings


def add_landings(self):
    log("landings", len(self.landings), "pieces", self.piece_count(), "ports", len(self.ports))
    att, n = self.attach, [0]

    def counted(*a):
        n[0] += 1
        if n[0] in (20, 200, 2000):
            log("attach calls", n[0])
        return att(*a)

    self.attach = counted
    _al(self)
    log("landings done")


eg._GraphBuilder.add_landings = add_landings

_solve = eg.solve_ir_drop


def solve(node_ids, edges, *a, **k):
    t = time.time()
    r = _solve(node_ids, edges, *a, **k)
    dt = time.time() - t
    if len(node_ids) > 1000:
        log("solve nodes", len(node_ids), "edges", len(edges), "secs", round(dt, 1))
    return r


eg.solve_ir_drop = solve
for name in ("build_resistance_graph", "terminal_resistance_matrix"):
    orig = getattr(eg, name)

    def wrap(*a, _o=orig, _n=name, **k):
        t = time.time()
        r = _o(*a, **k)
        if _n == "build_resistance_graph":
            log(_n, r.status, "nodes", len(r.nodes), "edges", len(r.edges), "secs", round(time.time() - t, 1))
        else:
            log(_n, r.status, "terminals", len(r.terminals), "solves", r.solves, "secs", round(time.time() - t, 1))
        return r

    setattr(eg, name, wrap)
    if hasattr(ep, name):
        setattr(ep, name, wrap)

sys.exit(main(sys.argv[1:]))
