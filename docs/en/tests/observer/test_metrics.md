# tests/observer/test_metrics.py

> 📅 Last Updated: 2026/11/26

## Purpose

Validates the event-driven metric aggregation logic of `celestialflow.observer.MetricsObserver`: external / upstream input counting, success / failure / skip counting, node running-status maintenance, and a per-node-isolated graph-level metric view. The `TaskInputEvent`s built by the tests explicitly carry `parent_ids`, which pins down the event shapes for the two sources: external injection and upstream delivery. `MetricsObserver` is currently the framework's only metrics observer implementation; it updates along with events and exposes read-only metric snapshots.

## Core Test Objects

| Class / Function | Source | Description |
|-----------|------|------|
| `MetricsObserver` | `celestialflow.observer` | Metrics observer that consumes `NodeStartEvent` / `NodeEndEvent` / `TaskInputEvent` / `TaskSuccessEvent` / `TaskFailEvent` / `TaskSkipEvent` events and aggregates metrics |
| `get_node_metrics(name)` | MetricsObserver | Returns a single node's metrics; returns `None` for an unregistered node |
| `get_graph_metrics()` | MetricsObserver | Returns a snapshot map of metrics for all registered nodes |
| `NodeStatus` | `celestialflow.runtime.util_types` | Node status enum (`NOT_STARTED` / `RUNNING` / `STOPPED`) |
| `_external_input` / `_upstream_input` | Helper functions | Build `TaskInputEvent`s for external input (`input_id=1`, `parent_ids=()`) and upstream delivery (`input_id=2`, `parent_ids=(1,)`, with `from_node`) |

## Test Coverage Matrix

### `TestMetricsObserverStorage` — Storage and Read

| Case | Coverage Target |
|------|---------|
| `test_unknown_node_returns_none` | `get_node_metrics("ghost")` returns `None` for an unregistered node |

### `TestMetricsObserverEvents` — Event Aggregation

| Case | Coverage Target |
|------|---------|
| `test_external_input_counted` | External input (`from_node=None`, `parent_ids=()`) only increases the receiver's count: `external_input == 1`, `input_total == 1` |
| `test_upstream_input_updates_both_sides` | Upstream delivery (`from_node="src"`, `parent_ids=(1,)`) writes the receiver's upstream count `upstream_counts` and the source's downstream count `downstream_counts` at the same time |
| `test_success_fail_skip_counts` | Success / failure / skip events write `succeeded` / `failed` / `skipped` respectively, and `processed` is their sum |
| `test_node_status_transitions` | After `on_event(NodeStartEvent("a", "serial", 1, 10.0))` the status is `RUNNING`, `start_time == 10.0` (taken directly from the event's `start_time`, no longer sampling `time.time()` inside the callback), and `end_time == 0.0`; after `on_event(NodeEndEvent("a", "serial", 1, 0.5, 20.0))` the status is `STOPPED` and `end_time == 20.0` |

### `TestMetricsObserverGraphView` — Graph-Level View

| Case | Coverage Target |
|------|---------|
| `test_cells_are_isolated_between_nodes` | The storage cells of different nodes do not affect each other: only the manipulated node's `succeeded` changes |
| `test_graph_metrics_covers_all_registered_nodes` | `get_graph_metrics()` covers all registered nodes (`{"a", "b"}`) |

## Key Data Flow

```mermaid
flowchart LR
    In[TaskInputEvent] --> M[MetricsObserver.on_event]
    Ok[TaskSuccessEvent] --> M
    Fail[TaskFailEvent] --> M
    Skip[TaskSkipEvent] --> M
    Start[NodeStartEvent] --> M
    End[NodeEndEvent] --> M
    M --> Cell[Aggregate per node storage cell]
    Cell --> G[get_node_metrics / get_graph_metrics]
```

> Metrics are stored in isolation per node; `downstream_counts` / `upstream_counts` record the real data delivery direction and count between nodes.

## How to Run

```bash
# Run all
pytest tests/observer/test_metrics.py -v

# Run storage / read tests only
pytest tests/observer/test_metrics.py -k "Storage" -v

# Run event aggregation tests only
pytest tests/observer/test_metrics.py -k "Events" -v

# Run graph-level view tests only
pytest tests/observer/test_metrics.py -k "GraphView" -v
```

## Notes

- `MetricsObserver` updates metrics in a purely event-driven way; tests directly build event objects and call `on_event(event)` to simulate the lifecycle, without running an actual task graph.
- Node timestamps are entirely event-driven: the `NodeStartEvent` branch takes `event.start_time` and writes it to `NodeMetrics.start_time`, resetting `end_time` to `0.0`; the `NodeEndEvent` branch takes `event.end_time` and writes it to `NodeMetrics.end_time`. Cases can therefore assert with fixed values such as `10.0` / `20.0` without tolerating clock jitter.
- One upstream delivery both writes the receiver (`upstream_counts` / `upstream_input`) and the source (`downstream_counts`), both within the same event.
- `TaskInputEvent.parent_ids` is a lineage field of the event (the tuple of upstream success event IDs), and is an empty tuple when data is injected directly from outside. The aggregation branch of `MetricsObserver` does not read this field; it only distinguishes external / upstream input by whether `from_node` is empty. The tests explicitly construct both shapes to pin down the event contract.
- The related implementation is located in `src/celestialflow/observer/core_metrics.py`.
