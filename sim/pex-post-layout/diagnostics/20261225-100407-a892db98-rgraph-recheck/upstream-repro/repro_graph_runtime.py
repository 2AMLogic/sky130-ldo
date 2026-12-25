"""Block-independent reproduction: resistance-graph run time on large nets.

Two synthetic metal plates joined by an N x N via lattice. The mesh has about
8*N*N pieces and N*N landings. Times the graph build and the terminal solve
separately for growing N, through the public functions of
klayout_tools.extract_resistance_graph.

Run: uvx --from klayout-tools==0.10.10 python repro_graph_runtime.py
"""

import time

import klayout.db as kdb
from klayout_tools.extract_resistance_graph import (
    LandingInput,
    PortInput,
    RoleInput,
    build_resistance_graph,
    terminal_resistance_matrix,
)

DBU = 0.001  # um per dbu step
PITCH = 2000
CAPS = {"max_cells": 10**6, "max_nodes": 10**7, "max_edges": 10**8}


def case(n, terminals=3):
    side = n * PITCH
    plate = kdb.Polygon(kdb.Box(0, 0, side, side))
    roles = [RoleInput("metal1", 0.125, (plate,)), RoleInput("metal2", 0.125, (plate,))]
    landings = [
        LandingInput(
            "metal1",
            "metal2",
            kdb.Box(i * PITCH + 500, j * PITCH + 500, i * PITCH + 700, j * PITCH + 700),
            0.04,
            1.0,
        )
        for i in range(n)
        for j in range(n)
    ]
    ports = [
        PortInput(f"t{k}", (("metal1", kdb.Box(k * PITCH, 0, k * PITCH + 300, 300)),))
        for k in range(terminals)
    ]
    start = time.perf_counter()
    graph = build_resistance_graph(roles, ports, landings, DBU, **CAPS)
    built = time.perf_counter()
    matrix = terminal_resistance_matrix(graph, dbu=DBU)
    solved = time.perf_counter()
    print(
        f"N={n:3d} landings={len(landings):5d} nodes={len(graph.nodes):6d} "
        f"build={built - start:8.2f}s solves={matrix.solves} "
        f"solve_total={solved - built:8.2f}s status={matrix.status}",
        flush=True,
    )


for size in (10, 20, 30, 40):
    case(size)
