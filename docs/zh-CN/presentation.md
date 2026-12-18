# CelestialFlow 技术分享

> 📅 最后更新日期: 2026/12/18

---

## Slide 1: 封面

# CelestialFlow

**下一代 Python 任务编排引擎**

- 轻量级 · 图驱动 · 高性能 · 可观测
- 版本 3.3.6 | Python 3.12+
- 支持 DAG / 环形图 / 分布式执行 / 可观测执行链路

---

## Slide 2: 项目背景与动机

### 为什么需要 CelestialFlow？

- **现有框架的痛点**：Airflow 依赖数据库调度、部署重；Prefect 偏云端 SaaS 模式；Ray 面向计算密集而非任务编排
- **真实需求驱动**：需要一个可嵌入 Python 程序、零外部依赖即可运行的任务图引擎
- **灵活性要求**：不仅支持 DAG，还要支持环形图（循环任务流）
- **高性能场景**：数据采集、ETL pipeline、批处理任务的并发编排
- **可观测性内建**：不是事后加监控，而是框架层面原生提供 metrics、日志、事件溯源

备注：
从实际工程场景出发——需要一个"像写代码一样自然"的任务编排工具，而非一个需要单独部署运维的平台。

---

## Slide 3: CelestialFlow 是什么

### 一句话定义

> 基于 Python 的轻量级图驱动任务编排框架，支持 DAG/环形图拓扑、多执行模式、事件溯源与状态上报，并提供可选的外部协作示例。

### 核心特性

- **图拓扑丰富**：Chain / Cross / Grid / Loop / Wheel / Complete 六种预置结构
- **多维执行模型**：图级 (serial/thread/async) × 节点级 (serial/thread/async) 组合
- **外部协作示例**：可用普通 `TaskExecutor` 对接 Redis / Go Worker 等外部系统
- **事件溯源**：集成 CelestialTree，任务全生命周期可追踪
- **状态上报链路**：通过 `PushObserver`（内部 `PushInlet` → `PushSpout`）与 `SnapshotTicker` / `InjectionTicker` 和 `celestialflow-web` 服务交换状态和控制指令
- **零平台依赖**：`pip install celestialflow`，一行代码即可运行

---

## Slide 4: 核心设计理念

### 设计哲学

- **图即程序 (Graph as Program)**
  - 以 `TaskGraph` 为执行单元，节点 (`TaskExecutor`) 为处理逻辑，边为数据流
  - 编排逻辑与业务逻辑彻底分离

- **信封模式 (Envelope Pattern)**
  - `TaskEnvelope` 封装原始任务 + CelestialTree 事件 ID
  - 透明地提供溯源与路由能力

- **终止信号协议 (Termination Protocol)**
  - `TerminationSignal` → `TerminationIdPool` 逐级合并
  - 确保 DAG 和环形图均能正确终止

- **指标即公民 (Metrics as First-Class)**
  - 图级 `MetricsObserver` 依据观察者事件维护每个节点的只读指标快照 `NodeMetrics`，线程安全实时计数

---

## Slide 5: 架构总览

### 系统架构图

```mermaid
graph TB
    subgraph 用户代码
        A[定义 TaskExecutor] --> B[构建 TaskGraph]
        B --> C[调用 graph.run]
    end

    subgraph CelestialFlow 核心
        C --> D[_build_analysis<br/>DAG检测/图分析]
        D --> E[_prepare_start<br/>启动上报与资源]
        E --> F{graph_mode}
        F -->|serial| G[串行启动节点]
        F -->|thread/async| H[并发启动节点]
        G --> I[TaskDispatch 执行任务]
        H --> I
    end

    subgraph 运行时基础设施
        I --> J[TaskInQueue / TaskOutQueue]
        I --> K[NodeMetrics 指标]
        I --> L[LogObserver / LifecycleObserver]
        I --> M[CelestialTree 事件]
    end

    subgraph 外部服务
        N[PushObserver<br/>PushInlet → PushSpout]
        O[HTTP API]
    end

    K --> N
    L --> N
    N --> O
```

备注：
自上而下：用户定义图结构 → 框架初始化资源和分析 → 按调度模式执行 → 运行时基础设施提供队列、指标、日志 → `PushObserver` 与快照/注入 ticker 可选地把状态同步到外部服务。

---

## Slide 6: 核心组件 — TaskGraph

### TaskGraph：图执行引擎

```python
TaskGraph(
    name: str,
    graph_mode: str = "serial",   # "serial" | "thread" | "async"
)
```

- **初始化**: 构造后通过 `graph.set_nodes(nodes=[...])` 设置节点，通过 `graph.connect(...)` 建立连接。源节点通过 SCC 凝聚自动计算
- **调度模式**：
  - `serial`：节点串行启动，依赖关系由队列自然保证
  - `thread` / `async`：节点并发启动，通过线程或协程并行执行
- **状态管理**：`node_dict`（节点对象集合）、`graph.get_metrics()`（返回 `MetricsView`，未运行前为 `None`；再调用 `get_node_metrics(...)` 取节点指标快照）、`get_node_meta()`（节点元信息）
- **图分析**：基于 NetworkX 构建有向图，检测 DAG 性质，计算拓扑层级

---

## Slide 7: 核心组件 — TaskExecutor / TaskSplitter / TaskRouter

### 继承关系

```mermaid
classDiagram
    BaseTaskNode <|-- TaskExecutor
    BaseTaskNode <|-- TaskSplitter
    BaseTaskNode <|-- TaskRouter
    class BaseTaskNode {
        +func: Callable
        +execution_mode: str
        +max_workers: int
        +max_retries: int
        +skip_func: Callable | None
        +delay_func: Callable | None
        +get_metrics(): MetricsView | None
        +run(init_tasks_dict)
        +run_async(init_tasks_dict)
    }

    class TaskExecutor {
        +name: str
    }
```

- **BaseTaskNode**：所有运行节点的基类，定义共性骨架（队列、metrics、生命周期）
- **TaskExecutor**：通用任务执行器，管理重试、缓存、并发策略；用户直接构造使用
- **TaskSplitter / TaskRouter**：图结构型特化节点，均直接继承 `BaseTaskNode`，改变下游分发语义
- **`graph.connect()`** 建立节点间的连接关系（上下游依赖）
- **`name` / `execution_mode`** 通过 `__init__()` 构造参数传入

---

## Slide 8: 核心组件 — 流控节点

### TaskSplitter & TaskRouter

| 特性 | TaskSplitter | TaskRouter |
|------|-------------|------------|
| 语义 | 1 → N（一对多拆分） | 1 → 1（条件路由） |
| 输入 | 单任务 | 单任务 |
| 输出 | tuple 中的每个元素成为独立任务 | `dict[str, Y]`（目标名 → 任务）路由到指定下游 |
| 计数器 | 拆分结果逐个计入下游 `downstream_counter` | 按每个路由目标分别计入 `downstream_counter` |
| 执行模式 | 默认 serial，可在创建时指定 | 默认 serial，可在创建时指定 |
| 重试 | 默认 0，可在创建时指定 | 默认 0，可在创建时指定 |

- **计数器传播**是确保下游 `is_tasks_finished()` 正确判断的关键设计
- Splitter/Router 的 `serial` / `max_retries=0` 为默认配置，可在构造时覆盖（具体参数见 `core_nodes.py`）

---

## Slide 9: 核心组件 — 队列与信封

### 数据流基础设施

```mermaid
graph LR
    A[Node A] -->|TaskOutQueue.put| Q1[Queue]
    Q1 -->|TaskInQueue.get| B[Node B]
    A -->|TaskOutQueue.put| Q2[Queue]
    Q2 -->|TaskInQueue.get| C[Node C]

    style Q1 fill:#f9f,stroke:#333
    style Q2 fill:#f9f,stroke:#333
```

- **TaskEnvelope**：`task`(原始任务) + `id`(CelestialTree 事件)
- **TaskInQueue**：
  - 多上游汇聚，按 `source` 名称追踪终止信号（`add_source_name`）
  - 所有上游均发送 `TerminationSignal` 后，合并为 `TerminationIdPool` 返回
- **TaskOutQueue**：
  - 广播模式 `put(item)` → 所有下游
  - 定向模式 `put_target(name, item)` → 指定下游（Router 使用）
- **终止协议**：保证无论 DAG 还是环形图，所有节点都能优雅退出

---

## Slide 10: 执行模型

### 两层执行维度

```mermaid
graph TD
    subgraph 图级调度 graph_mode
        A[serial: 节点串行启动]
        B[thread / async: 节点并发启动]
    end

    subgraph 节点级 execution_mode
        C[serial: 主线程内串行处理任务]
        D[thread: ThreadPoolExecutor]
        E[async: asyncio + Semaphore]
    end

    A --> C
    A --> D
    A --> E
    B --> C
    B --> D
    B --> E
```

| 层级 | 选项 | 说明 |
|------|------|------|
| 图级 `graph_mode` | `serial` / `thread` / `async` | 控制节点间串行 vs 并发启动 |
| 节点级 `execution_mode` | `serial` / `thread` / `async` | 节点内任务的并发策略 |

备注：
每个节点都持有自己的 `TaskDispatch`，因此节点级 `async` 在任务图模式下同样可用。

---

## Slide 11: 指标与去重系统

### MetricsObserver / NodeMetrics — 线程安全的实时计数

- **图级观察者**：`MetricsObserver` 作为 `Observer` 依据事件写入每个节点的计数、状态与运行起始时间，并通过 `MetricsView` 协议暴露只读快照 `NodeMetrics`
- **核心计数项**（`NodeMetrics` 字段）：
  - `external_input`：外部注入任务数（经注入/`put_task` 进入）
  - `upstream_input` / `upstream_counts`：各上游节点投递的任务计数（按名称分别记录）
  - `downstream_counts`：发往各下游节点的任务计数
  - `succeeded`：成功处理数
  - `failed`：最终失败数（超出重试次数）
  - `skipped`：跳过任务数（框架保留的去重/跳过计数维度）
  - `running`：正在执行的任务数，由 `TaskStartEvent` 登记、`TaskSuccessEvent` / `TaskFailEvent` 移除
  - `processed`：`succeeded + failed + skipped`
  - `pending`：`input_total - processed`

- **状态与时间**：`NodeStatus`（`NOT_STARTED`/`RUNNING`/`STOPPED`）由 `MetricsObserver.on_event()` 在收到 `NodeStartEvent` / `NodeEndEvent` 时维护；`start_time` / `end_time` 直接取对应事件携带的 `timestamp` 字段，指标观察者不自行采样系统时间
- **终止判定**：`is_tasks_finished()` 比较输入与已处理计数

---

## Slide 12: 外部协作示例 — Redis Demo

### 用普通 TaskExecutor 对接 Redis / Go Worker

```mermaid
sequenceDiagram
    participant Local as 本地 Graph
    participant Redis as Redis Server
    participant Remote as 外部 Worker

    Local->>Redis: TaskExecutor(redis_push)<br/>RPUSH task JSON
    Redis->>Remote: 外部 Worker<br/>BLPOP 阻塞获取
    Remote->>Remote: 执行任务
    Remote->>Redis: HSET 写回结果
    Redis->>Local: TaskExecutor(redis_wait)<br/>轮询 HGET 获取结果
    Local->>Redis: HDEL 删除结果
```

| 组件 | 角色 | Redis 操作 | 定位 |
|------|------|-----------|------|
| `redis_push()` | 序列化并推送任务 | `RPUSH` | demo helper |
| 外部 Worker / `redis_pop()` | 阻塞拉取任务 | `BLPOP` | 桥接 Redis 输入 |
| `redis_wait()` | 等待远程结果 | `HGET` → `HDEL` | demo helper |

- **协议位置**：这是一组 demo/helper 协议，不属于框架内建节点
- **安装方式**：运行该方案时需要额外安装 `redis` 并启动 Redis 服务
- **设计意图**：展示如何把外部消息系统接入普通 `TaskExecutor`

---

## Slide 13: 与 CelestialTree 的集成

### 事件溯源与任务血缘

- **CelestialTree**：层次化事件追踪系统（独立项目 `celestialtree`，需额外安装）
- **集成点**：
  - `TaskGraph.set_ctree(ctree_client)` / `TaskExecutor.set_ctree(ctree_client)` 注入外部事件客户端
  - 默认使用 `LocalEventClient()`，不依赖 CelestialTree 服务
  - `TaskEnvelope.id` 存储 CelestialTree 事件 ID
  - `TerminationSignal.id` / `TerminationIdPool.ids` 传播终止事件

- **追踪粒度**：
  - 每个任务封装时获得唯一事件 ID
  - Splitter / Router 派生的下游任务通过 `TaskInputEvent.parent_ids` 关联输入事件
  - 终止信号合并 → 事件 ID 池聚合
  - 全链路从输入到完成可回溯

- **设计取舍**：事件追踪为可选依赖；默认本地模式仅生成事件 ID，需要远端追踪时再额外安装 `celestialtree`

---

## Slide 14: 持久化与错误处理

### Persistence 模块

```mermaid
graph LR
    subgraph 事件源
        E["事件<br/>GraphStartEvent / TaskSuccessEvent / ..."]
    end

    subgraph 观察者层
        S1[LogObserver] --> A[LogInlet]
        S2[LifecycleObserver] --> C[LifecycleInlet]
    end

    subgraph 生产端
        A -->|Queue| B[LogSpout]
        C -->|Queue| D[LifecycleSpout]
    end

    subgraph 消费端
        B --> E2["logs/flow_log(DATE).log"]
        D --> F["lifecycles/DATE/flow_lifecycle(HH-MM-SS-ms).sqlite3"]
    end

    E --> S1
    E --> S2
```

- **Observer → Inlet → Spout 三层**：
  - Observer 端（线程安全）：在统一的 `on_event(event)` 中把事件翻译为 `LogRecord` / `LifecycleRecord`（`InsertRecord` 等 frozen dataclass）
  - Inlet 端（线程安全）：只继承 `BaseInlet`，通过 `send(record)` 把记录写入共享队列
  - Spout 端（守护线程）：从队列消费，写入存储
  - 观察者的 `start()` / `stop()` 负责成对启停 inlet 与 spout，通过 `TerminationSignal` 优雅停止

- **日志分级**：`TRACE(0) → DEBUG(10) → SUCCESS(20) → INFO(30) → WARNING(40) → ERROR(50) → CRITICAL(60)`

- **错误持久化**：SQLite 采用 `status`（当前状态快照）+ `events` / `event_parents`（事件账本与血缘）三表；状态记录含 `node`、`error_type`、`error_message`、`task_json`、`result_json`、`retry_times` 等字段，并以 `input_event_id` / `current_event_id` 区分输入事件与当前事件身份

- **错误分析工具**：`load_task_error_records()`、`load_task_result_records()`、`load_tasks_grouped_by_node()` 按维度读取并聚合失败/成功任务

---

## Slide 15: 异常体系

### 结构化异常层次

```
CelestialFlowError (基类)
├── ConfigurationError
│   ├── InvalidOptionError
│   │   └── CallableParameterKindError   (可调用对象参数 kind 非法)
│   └── GraphStructureError
│       ├── DuplicateNodeError           (重复节点名)
│       ├── UnknownNodeError             (未知节点名)
│       ├── NodeNotFoundError            (图中未找到节点)
│       └── InvalidStructureError        (无效图结构输入)
├── RuntimeStateError
│   └── InitializationError              (初始化错误)
├── CelestialFlowTimeoutError            (超时错误)
├── RemoteWorkerError                    (Redis 远程执行失败)
├── ReporterError                        (上报器错误)
├── PersistedError                       (持久化恢复的错误摘要)
├── TerminationMergeError                (终止信号合并错误)
└── UnconsumedError                      (未消费的队列任务)
```

- **InvalidOptionError**：自动生成 "Invalid field: value. Valid options are (...)" 提示信息
- **快速反馈**：配置级错误在图启动前就抛出，而非运行时

---

## Slide 16: 状态上报链路 — 架构

### 核心组成

| 层 | 技术 | 用途 |
|----|------|------|
| 运行侧 | `PushObserver` / `PushInlet` / `PushSpout` | `PushObserver` 推送图元信息、会话下线、错误与终态快照；`SnapshotTicker` 周期推送状态快照；`InjectionTicker` 拉取注入 |
| 协议 | HTTP + JSON | 通过 push / pull 接口完成双向同步 |
| 控制侧 | 外部服务 | 返回注入任务和终止信号 |
| 存储侧 | SQLite + 日志 | 错误记录和结构化日志仍由主仓负责持久化 |

- **主仓职责**：`PushObserver` 统一翻译事件并入队，`PushSpout` 负责 HTTP 发送，`SnapshotTicker` 提供周期快照，`InjectionTicker` 轮询任务注入
- **外部服务职责**：消费状态数据并按需提供监控界面或控制台

---

## Slide 17: 状态上报链路 — 功能

### 三类核心能力

**1. 状态同步**
- 推送图元信息、会话下线、图级状态快照
- 通过 `session_id` 标识会话，服务端据此区分/下线会话

**2. 错误同步**
- 基于事件 ID 增量推送错误记录
- 复用本地 lifecycle SQLite 作为错误数据来源

**3. 任务注入**
- 从远程服务拉取待注入任务与终止信号
- 注入过程不阻塞主执行流程

---

## Slide 18: 上报 / 注入 API 一览

### REST 接口设计

| 方向 | 端点 | 数据 |
|------|------|------|
| Push | `/api/push_graph_meta` | 图元信息（图结构 + 拓扑 + 节点元信息） |
| Push | `/api/push_error` | 增量推送任务错误记录 |
| Push | `/api/push_snapshot` | 图级状态快照（状态、成功/失败/跳过/待处理计数） |
| Push | `/api/shutdown_session` | 通知会话下线 |
| Pull | `/api/pull_injection` | 待注入任务与终止信号 |

- **主仓不再内建 Web 前端**：这里只定义 `PushObserver` / `PushInlet` / `PushSpout` 实际使用的同步接口
- **接口设计目标**：让外部服务可以自由实现监控面板、控制台或审计系统

---

## Slide 19: 性能设计与优化

### 关键性能决策

- **零拷贝终止检测**
  - `is_tasks_finished()` = 原子计数器比较，无需遍历队列或扫描状态

- **工厂化队列后端**
  - 框架内部按 `execution_mode` 选择 `TaskInQueue` / `TaskOutQueue` 的串行或并发实现
  - 串行模式零同步开销

- **指标写读分离**
  - `MetricsObserver` 用一把 `threading.Lock` 保护按节点组织的计数字典（含执行中任务集合 `_running`），无需在每个计数器上单独包装锁
  - 读取时在锁内构造不可变的 `NodeMetrics` 快照，运行期间可随时通过 `get_metrics()` 查询

- **前端增量渲染（celestialflow-web）**
  - 外部 Web 项目对状态做变更检测，仅 re-render 变化的 DOM 区域

---

## Slide 20: 预置图结构

### 六种开箱即用的拓扑模板

```mermaid
graph LR
    subgraph TaskChain
        direction LR
        C1[A] --> C2[B] --> C3[C]
    end

    subgraph TaskLoop
        direction LR
        L1[A] --> L2[B] --> L3[C]
        L3 -.->|循环| L1
    end

    subgraph TaskCross
        direction TB
        X1[A1] --> X3[B1]
        X1 --> X4[B2]
        X2[A2] --> X3
        X2 --> X4
    end
```

| 结构 | 拓扑类型 | 说明 |
|------|---------|------|
| `TaskChain` | DAG (线性) | 顺序串联 A→B→C |
| `TaskCross` | DAG (全连接) | 层间全连接 |
| `TaskGrid` | DAG (网格) | 向右+向下连接 |
| `TaskLoop` | 环形 | 尾节点回连头节点 |
| `TaskWheel` | 环形+Hub | 中心节点连接环上所有节点 |
| `TaskComplete` | 全连接 | 所有节点互连 |

- **强制 DAG**：Chain 和 Grid 支持 `graph_mode="serial"`（节点串行启动）
- **环形图**：Loop / Wheel / Complete 必须使用 `graph_mode="thread"` 或 `"async"`（串行启动会因存在环而报错）

---

## Slide 21: 与其他框架对比

### CelestialFlow vs 主流框架

| 特性 | CelestialFlow | Airflow | Prefect | Ray |
|------|--------------|---------|---------|-----|
| **核心定位** | 嵌入式任务图引擎 | 平台级调度系统 | 云原生工作流 | 分布式计算框架 |
| **安装复杂度** | `pip install` 即用 | 需要数据库 + 调度器 | 需要 Server/Cloud | 需要 Ray Cluster |
| **图类型** | DAG + 环形图 | 仅 DAG | 仅 DAG | 无限制（Actor 模型） |
| **环形任务支持** | 原生支持（Loop/Wheel） | 不支持 | 不支持 | 手动实现 |
| **执行模式** | serial/thread/async | Celery/K8s/Local | Dask/K8s | Ray Worker |
| **进程级隔离** | 无（线程级隔离） | Executor 级 | Dispatch 级 | 默认隔离 |
| **外部监控对接** | HTTP 上报接口 | 内置 Web UI | 内置 Cloud UI | Ray Dashboard |
| **事件溯源** | CelestialTree 集成 | 无原生支持 | 无原生支持 | 无原生支持 |
| **学习曲线** | 低（纯 Python API） | 中高 | 中 | 中高 |
| **部署形态** | 库 / CLI | 独立平台 | 独立平台/SaaS | 独立集群 |

---

## Slide 22: 使用场景

### 适合 CelestialFlow 的场景

- **数据采集 Pipeline**
  - 多阶段爬虫：URL 发现 → 页面下载 → 内容提取 → 数据入库
  - 多阶段天然并发，配合失败重试提升抓取稳定性

- **ETL / 数据处理**
  - Splitter 拆分大批量 → 多 Worker 并发处理 → Router 分流结果
  - JSONL 失败日志 → 精准重试

- **批量 API 调用**
  - `thread` 模式高并发调用外部 API
  - 内置重试 + 错误缓存

- **实时流处理（轻量级）**
  - Loop 结构实现持续拉取 → 处理 → 回写
  - 可通过外部消息队列 / Worker 示例做横向扩展

- **机器学习 Pipeline**
  - 数据预处理 → 特征工程 → 模型训练 → 评估
  - thread 模式并发处理数据管线

---

## Slide 23: Demo 数据流

### 典型 Pipeline 示例

```mermaid
graph LR
    A["🔗 URL 发现<br/>(TaskExecutor)"] -->|urls| B["📥 页面下载<br/>(TaskExecutor, thread×20)"]
    B -->|html| C["🔀 内容路由<br/>(TaskRouter)"]
    C -->|type=article| D["📝 文章提取<br/>(TaskExecutor, thread×10)"]
    C -->|type=image| E["🖼 图片提取<br/>(TaskExecutor, thread×10)"]
    D -->|data| F["💾 数据存储<br/>(TaskExecutor)"]
    E -->|data| F
```

**执行配置示例**：
```python
from celestialflow import TaskExecutor, TaskRouter, TaskGraph

discover = TaskExecutor("discover_urls", discover_urls, execution_mode="serial")
download = TaskExecutor(
    "download_page", download_page, execution_mode="thread", max_workers=20
)
router = TaskRouter("classify", classify_content)
extract_article = TaskExecutor(
    "extract_article", extract_article, execution_mode="thread", max_workers=10
)
extract_image = TaskExecutor(
    "extract_image", extract_image, execution_mode="thread", max_workers=10
)
store = TaskExecutor("save_to_db", save_to_db, execution_mode="serial")

graph = TaskGraph("crawler", graph_mode="thread")
graph.set_nodes(
    nodes=[discover, download, router, extract_article, extract_image, store]
)
graph.connect([discover], [download])
graph.connect([download], [router])
graph.connect([router], [extract_article, extract_image])
graph.connect([extract_article, extract_image], [store])

graph.run({"discover_urls": [seed_urls]})
```

---

## Slide 24: 分布式 Demo 数据流

### Redis 外部协作示例

```mermaid
graph LR
    subgraph 本地 Graph
        A[预处理节点] --> B[TaskExecutor<br/>redis_push]
        E[TaskExecutor<br/>redis_wait] --> F[后处理节点]
    end

    subgraph Redis
        B -->|"JSON{id,task}"| C[(Redis List)]
        C --> D[(Redis Hash)]
        D -->|"result"| E
    end

    subgraph 外部 Worker
        C -->|BLPOP| G[redis_pop / worker]
        G --> H[执行任务]
        H -->|HSET| D
    end
```

- 本地 Graph 通过普通 `TaskExecutor("redis_push", redis_push)` 推送任务到 Redis List
- 外部 Worker 或 `redis_pop()` 从 Redis 拉取任务并执行
- 结果写回 Redis Hash，本地 `TaskExecutor("redis_wait", redis_wait)` 轮询获取
- **横向扩展**：启动多个 Worker 实例即可并行消费

---

## Slide 25: 设计权衡 (Trade-offs)

### 关键设计决策

| 决策 | 选择 | 取舍 |
|------|------|------|
| 环形图支持 | 信号合并协议 | 增加终止逻辑复杂度，换取拓扑灵活性 |
| 节点 `execution_mode` | serial/thread/async | 保持简单可靠的线程模型 |
| 日志架构 | Queue + Spout 线程 | 增加一个守护线程，换取线程安全写入 |
| 外部结果获取 | 轮询 HGET (0.1s) | Demo 层实现简单可靠，但非实时推送 |
| 状态上报 | Reporter pull/push 协议 | 增加远端接口约定，换取监控与控制解耦 |
| CelestialTree 集成 | 可选依赖 + NullClient | 不追踪时零开销，但需要额外配置 |

备注：
每个设计决策都有取舍。CelestialFlow 优先选择"简洁 + 可靠 + 零部署依赖"的方案，在复杂性和功能性之间取平衡。

---

## Slide 26: 可扩展性设计

### 模块解耦思想

- **Node 即插件**
  - 实现一个 `func` → 包装为 `TaskExecutor` → 接入任意图
  - 内置 Splitter / Router 是 Executor 的特化；Redis 协作由 demo 展示接入方式

- **Queue 后端可替换**
  - 框架内部按 `execution_mode` 选择 `TaskInQueue` / `TaskOutQueue` 的串行或并发实现

- **指标后端可扩展**
  - `MetricsObserver` 通过 `MetricsView` 协议暴露只读快照，可按需替换或扩展指标实现
  - 上游/下游计数器按节点名分别记录，便于扩展

- **持久化可定制**
  - Spout-Inlet 模式，只需实现 `_handle_record()` 即可自定义输出目标

- **状态上报链路可替换**
  - 只约束 `PushObserver` 经 `PushInlet` / `PushSpout` 使用的 push / pull 协议
  - 外部服务可独立演进，不与主仓强绑定

---

## Slide 27: 未来规划 (Roadmap)

### 演进方向

- **调度增强**
  - 基于优先级的任务调度
  - 动态资源感知（CPU/内存）自动调节 max_workers

- **分布式增强**
  - Kafka / RabbitMQ 作为可选传输后端
  - 分布式一致性保障（exactly-once 语义）

- **可观测性增强**
  - OpenTelemetry 集成
  - Prometheus metrics 导出
  - 告警规则配置

- **开发者体验**
  - 装饰器语法定义节点
  - 更成熟的外部监控与控制工具链
  - 更丰富的内置节点模板

- **生态系统**
  - CelestialTree 深度集成（因果推断、影响分析）
  - 插件市场机制

---

## Slide 28: 总结

### CelestialFlow — 核心价值

- **轻量嵌入**：`pip install` 即用，无外部服务依赖，嵌入任意 Python 项目
- **拓扑灵活**：DAG + 环形图，六种预置结构，自定义任意拓扑
- **执行模型丰富**：双层维度组合（图级 × 节点级），适配任意并发场景
- **外部协作友好**：可按需接入 Redis / Go Worker 等外部系统进行横向扩展
- **全链路追踪**：CelestialTree 事件溯源 + JSONL 错误持久化
- **可观测性内建**：状态快照、日志、错误持久化与可选状态上报

### 一句话

> **用写 Python 的方式，编排任意复杂的任务流。**

---

## Slide 29: Q&A

# 感谢聆听

**CelestialFlow** — 图驱动 · 轻量级 · 高性能 · 可观测

- 版本：3.3.6
- Python：3.12+
- 依赖：`pip install celestialflow`

---
