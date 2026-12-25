"""Sizes-only probe (writes to /tmp): build each net's graph pieces, skip port attach and solve.

Its extraction output is discarded; only the logged sizes are used.
"""
import collections
import sys

import klayout_tools.extract_graph_ports as gp
import klayout_tools.extract_resistance_graph as eg
from klayout_tools.cli import main

state = {}


def skip_ports(self):
    state["terminals"] = sum(1 for p in self.ports if p.terminal)
    state["ports"] = len(self.ports)


def skip_landings(self):
    per = collections.Counter()
    for (role, poly), grid in self.grids.items():
        per[role] = max(per[role], len(grid))
    state.update(landings=len(self.landings), pieces=self.piece_count(),
                 max_cells_per_polygon=dict(per))


eg._GraphBuilder.add_ports = skip_ports
eg._GraphBuilder.add_landings = skip_landings


def no_solve(graph, *a, **k):
    return eg._no_result("unsupported", (), [])


eg.terminal_resistance_matrix = no_solve

cls = next(v for v in vars(gp).values()
           if isinstance(v, type) and "begin_net" in vars(v))
_attach = cls.attach


def attach(self, entry, net, dbu):
    state.clear()
    _attach(self, entry, net, dbu)
    print("SIZE", entry["net"], state, file=LOG, flush=True)


cls.attach = attach
LOG = open("/tmp/sizes1033.txt", "w")
sys.exit(main(sys.argv[1:]))
