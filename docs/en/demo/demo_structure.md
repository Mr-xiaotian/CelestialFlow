# demo/demo_structure.py

> 📅 Last Updated: 2026/11/26

## Objective

Demonstrates the various predefined graph structures (DAG and cyclic graphs) in `core_structure.py`, showcasing how CelestialFlow builds and runs chain, cross, grid, loop, wheel, complete graph, and other topologies.

> The forest example (two independent tree-shaped DAGs) resides in `demo_forest()` of [demo_web.md](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/en/demo/demo_web.md), not in this file.

## Demo Structures

### DAG (Directed Acyclic Graph)

| Function | Structure | Description |
|------|------|------|
| `demo_chain` | TaskChain | 5-node linear chain (`NodeA`~`NodeE`), each node `execution_mode="serial"` |
| `demo_cross` | TaskCross | 3-layer cross structure (3→1→3) |
| `demo_network` | TaskCross | Multi-layer multi-branch network (2→3→1) |
| `demo_star` | TaskCross | Center node pointing to multiple edge nodes |
| `demo_fanin` | TaskCross | Multiple source nodes merging into one sink node |
| `demo_grid` | TaskGrid | 4×4 thread grid |

#### Chain — `demo_chain`

```mermaid
flowchart LR
    A["NodeA<br/>square"] --> B["NodeB<br/>square"]
    B --> C["NodeC<br/>square"]
    C --> D["NodeD<br/>square"]
    D --> E["NodeE<br/>square"]
```

Linear 5-node chain; data passes sequentially through `NodeA → NodeB → NodeC → NodeD → NodeE`, each node performing a square operation (`square`, with a 1-second sleep). Built with `TaskChain`, started via `chain.run({"NodeA": list(range(20))})`; that call uses the default `if_put_signal=True`, so a termination signal is injected automatically when the run finishes.

#### Cross — `demo_cross`

```mermaid
flowchart LR
    subgraph Layer1["Layer 1"]
        A["NodeA"]
        B["NodeB"]
        C["NodeC"]
    end
    subgraph Layer2["Layer 2"]
        D["NodeD"]
    end
    subgraph Layer3["Layer 3"]
        E["NodeE"]
        F["NodeF"]
        G["NodeG"]
    end

    A --> D
    B --> D
    C --> D
    D --> E
    D --> F
    D --> G
```

3-layer cross structure (3→1→3), built with `TaskCross`, started via `cross.run(...)`. Each node uses `add_one_sleep`, where `NodeD` has `max_workers=5` and the rest have 2.

#### Network — `demo_network`

```mermaid
flowchart LR
    subgraph Input["Input layer"]
        A1["A1"]
        A2["A2"]
    end
    subgraph Hidden["Hidden layer"]
        B1["B1"]
        B2["B2"]
        B3["B3"]
    end
    subgraph Output["Output layer"]
        C["C"]
    end

    A1 --> B1
    A1 --> B2
    A1 --> B3
    A2 --> B1
    A2 --> B2
    A2 --> B3
    B1 --> C
    B2 --> C
    B3 --> C
```

Multi-layer multi-branch network topology (2→3→1), simulating a neural network's forward propagation structure. All nodes use `add_one_sleep`.

#### Star — `demo_star`

```mermaid
flowchart LR
    Core["Core<br/>square"] --> Side1["Side1<br/>add_5"]
    Core --> Side2["Side2<br/>add_10"]
    Core --> Side3["Side3<br/>add_15"]
```

Center node `Core` (`square`) distributes computation results to multiple edge nodes (`add_5` / `add_10` / `add_15`); each edge node processes independently.

#### Fan-In — `demo_fanin`

```mermaid
flowchart LR
    Source1["Source1<br/>add_5"] --> Merge["Merge<br/>add_one_sleep"]
    Source2["Source2<br/>add_10"] --> Merge
    Source3["Source3<br/>square"] --> Merge
```

Multiple source nodes `Source1`, `Source2`, `Source3` feed computation results into a single merge node `Merge`.

#### Grid — `demo_grid`

```mermaid
flowchart TD
    Grid00["Grid00"] --> Grid01["Grid01"]
    Grid00 --> Grid10["Grid10"]
    Grid01 --> Grid02["Grid02"]
    Grid01 --> Grid11["Grid11"]
    Grid10 --> Grid11["Grid11"]
    Grid10 --> Grid20["Grid20"]
    Grid02 --> Grid03["Grid03"]
    Grid02 --> Grid12["Grid12"]
    Grid11 --> Grid12["Grid12"]
    Grid11 --> Grid21["Grid21"]
    Grid20 --> Grid21["Grid21"]
    Grid20 --> Grid30["Grid30"]
    Grid03 --> Grid13["Grid13"]
    Grid12 --> Grid13["Grid13"]
    Grid12 --> Grid22["Grid22"]
    Grid21 --> Grid22["Grid22"]
    Grid21 --> Grid31["Grid31"]
    Grid30 --> Grid31["Grid31"]
    Grid13 --> Grid23["Grid23"]
    Grid22 --> Grid23["Grid23"]
    Grid22 --> Grid32["Grid32"]
    Grid31 --> Grid32["Grid32"]
    Grid23 --> Grid33["Grid33"]
    Grid32 --> Grid33["Grid33"]
```

4×4 grid topology; data injected from top-left `Grid00` and propagates layer by layer toward the bottom-right `Grid33`.

### Cyclic Graphs

| Function | Structure | Description |
|------|------|------|
| `demo_loop` | TaskLoop | 3-node closed loop, self-locking structure |
| `demo_wheel` | TaskWheel | Center node + 4 ring nodes |
| `demo_complete` | TaskComplete | 3-node complete graph, all pairwise connected |
| `demo_multi_cycle` | TaskGraph | Multi-cycle interconnected graph: 3 groups of 2-node cycles (A/B/C), A2 fans out to B1 and C1 |

#### Loop — `demo_loop`

```mermaid
flowchart TD
    A["NodeA<br/>sleep_1"] --> B["NodeB<br/>sleep_1"]
    B --> C["NodeC<br/>sleep_1"]
    C -.->|loopback| A
```

3-node closed-loop self-locking structure, built with `TaskLoop`. All nodes use `sleep_1` to return the input as-is; once a task enters, it keeps cycling through A → B → C → A until terminated externally.

#### Wheel — `demo_wheel`

```mermaid
flowchart TD
    Core["Core<br/>sleep_1"] --> Side1["Side1<br/>sleep_1"]
    Core --> Side2["Side2<br/>sleep_1"]
    Core --> Side3["Side3<br/>sleep_1"]
    Core --> Side4["Side4<br/>sleep_1"]
    Side1 -.->|loopback| Core
    Side2 -.->|loopback| Core
    Side3 -.->|loopback| Core
    Side4 -.->|loopback| Core
```

Wheel topology: center `Core` distributes tasks to 4 ring nodes; after processing, ring nodes loop back to `Core`, rotating continuously. Built with `TaskWheel`.

#### Complete — `demo_complete`

```mermaid
flowchart TD
    N1["Node1<br/>sleep_1"] <--> N2["Node2<br/>sleep_1"]
    N1 <--> N3["Node3<br/>sleep_1"]
    N2 <--> N3
```

3-node complete graph, all nodes connected pairwise. Built with `TaskComplete`; all nodes use `sleep_1`, and data keeps flowing through the fully connected topology.

#### Multi-Cycle — `demo_multi_cycle`

```mermaid
flowchart TD
    subgraph CycleA["Cycle A"]
        A1["A1"] --> A2["A2"]
        A2 -.->|loopback| A1
    end

    subgraph CycleB["Cycle B"]
        B1["B1"] --> B2["B2"]
        B2 -.->|loopback| B1
    end

    subgraph CycleC["Cycle C"]
        C1["C1"] --> C2["C2"]
        C2 -.->|loopback| C1
    end

    A2 --> B1
    A2 --> C1
```

3 groups of 2-node cycles (A/B/C); `A2` fans out to `B1` and `C1`, achieving multi-cycle interconnection. Manually assembled with the generic `TaskGraph` + `set_nodes` / `connect`.

## Key Configuration

- DAG structures: `TaskChain` of `demo_chain` does not explicitly pass `graph_mode` (default `"thread"`), and its 5 nodes all use `execution_mode="serial"`; the nodes of `demo_cross` / `demo_network` / `demo_star` / `demo_fanin` / `demo_grid` mostly use `execution_mode="thread"`
- `demo_grid`: `TaskGrid` uses the default `graph_mode="thread"` (the source does not explicitly pass `graph_mode`)
- Cyclic graphs: `demo_loop` / `demo_wheel` / `demo_complete` / `demo_multi_cycle` all explicitly pass `if_put_signal=False` (i.e., no automatic termination signal is injected); `demo_chain` uses the default `if_put_signal=True`
- The source does not call `set_ctree()` and does not depend on `celestialtree`; events use the default `LocalEventClient`
- `demo_network`, `demo_star`, `demo_fanin`, and `demo_wheel` are defined but not called by `__main__`

## Potential Issues

1. **Long execution time**: `demo_chain` (20 tasks × 5 nodes, `execution_mode="serial"`) and `demo_grid` (4×4 grid, `add_one_sleep` includes a 1-second sleep) both accumulate a lot of sleep; `__main__` runs the six demos in sequence, so the overall duration can reach several minutes.
2. **Cyclic graphs will not stop automatically**: All four cyclic graph examples explicitly pass `if_put_signal=False`. The node functions uniformly use `sleep_1` (returns the input as-is and throws no exceptions), so tasks loop forever; prepare **Ctrl+C** for manual termination before running.
3. **Sleep latency accumulation**: `square`, `sleep_1`, and `add_one_sleep` all include a 1-second sleep; when there are many tasks, the total duration grows noticeably.
4. **No assertions**: Only verifies that the framework can start and run; does not check result values.

## How to Run

```bash
python demo/demo_structure.py
```

> **Note**: `__main__` calls `demo_chain()`, `demo_cross()`, `demo_grid()`, `demo_loop()`, `demo_complete()`, and `demo_multi_cycle()` in sequence. Among them, `demo_loop`, `demo_complete`, and `demo_multi_cycle` are cyclic graphs and may run continuously, so be prepared to press **Ctrl+C** to terminate manually. To run other structures (such as `demo_network`, `demo_star`, etc.), call the corresponding function directly inside `__main__`.

## Expected Behavior

The source does not register any observer and has no `print` statements, so it **will not print per-task logs or a `Summary`**; the terminal will only have the framework's own runtime logs.

- `demo_chain` / `demo_cross` / `demo_grid`: These are DAGs (`if_put_signal` defaults to `True`), so they end automatically once tasks are processed. In `demo_chain`, the 20 tasks pass serially through 5 nodes that each include a 1-second sleep; in `demo_grid`, within `Grid00`'s input `range(10)` the value `0` triggers `add_one_sleep`'s `ValueError`, and the remaining tasks propagate along the grid.
- `demo_loop`: After startup, tasks loop endlessly between `NodeA → NodeB → NodeC → NodeA`; the process will not exit by itself and requires **Ctrl+C**.
- Because `__main__` blocks at `demo_loop()`, the later `demo_complete()` and `demo_multi_cycle()` are not executed in the same process; to observe those two structures, call them separately.
- `demo_complete` / `demo_multi_cycle` likewise use `if_put_signal=False` and will also loop continuously when run on their own.

> If you need task-level output, you can register `PrintObserver` on a node or graph yourself; this script performs no printing by default.

## Dependencies

- `celestialflow` (`TaskGraph`, `TaskChain`, `TaskCross`, `TaskGrid`, `TaskLoop`, `TaskWheel`, `TaskComplete`, `TaskExecutor`)
- `demo_utils`
