# bench/bench_mpqueue_vs_shared_memory.py

> 📅 最后更新日期: 2026/12/18

## 目标

在更复杂的生产者-消费者拓扑（SPSC、MPSC、SPMC）下，对比 `multiprocessing.Queue` 与基于 `shared_memory` 的自定义环形缓冲区性能，为高吞吐跨进程通信场景提供选型参考。

> **注意**：框架已移除 `process` 图模式及内部 multiprocessing 依赖（见 change log），因此本脚本结果不再反映框架当前内部行为，仅作为跨进程 IPC 性能的历史参考。

## 测试内容

| 拓扑 | 生产者 | 消费者 | 说明 |
|------|--------|--------|------|
| SPSC | 1 | 1 | 单生产者单消费者 |
| MPSC | 4 | 1 | 多生产者单消费者 |
| SPMC | 1 | 4 | 单生产者多消费者 |

- **规模**：`COUNT = 100_000`，`REPEAT = 3`
- **负载**：两种机制传输的都是 **bytes payload**（`int` 模式为 `struct.pack("<Q", i)`，其余模式为 UTF-8 字符串字节）；`MPQueue` 仍需对 bytes 做 pickle，而 SharedMemory ring 直接读写原始字节，不经过序列化
- **SharedMemory 配置**：`SLOT_COUNT = 1024`，每个 slot 大小 = 4B 长度前缀 + `payload_max_bytes(mode)`（`int` 8 / `small` 32 / `medium` 160 / `large` 4200）
- **同步原语**：`Lock`（保护读写索引）、`Semaphore`（空/满槽位计数）
- **校验**：按拓扑把 `COUNT` 均分给生产者与消费者，比较汇总后的 `consumed` 与 `checksum`（`int` 为等差数列求和，其余为 payload 长度之和），不一致抛 `RuntimeError`
- **启动方式**：`__main__` 中尝试 `set_start_method("spawn")`，已设置过则忽略 `RuntimeError`

## 关键实现

### SharedMemory Ring 协议
1. **Producer**：`empty_slots.acquire()` → `write_lock` 下认领 slot、写入长度前缀与 payload → `full_slots.release()`
2. **Consumer**：`full_slots.acquire()` → `read_lock` 下认领 slot、读取 payload → `empty_slots.release()`
3. **关键设计**：`full_slots.release()` 在锁外执行，最大化并发度；MPSC 下必须让 `write_lock` 覆盖整段 payload 写入，否则消费者可能读到写了一半的 slot
4. 每个进程在 `finally` 中 `shm.close()`，主进程在所有子进程结束后 `shm.close()` + `shm.unlink()`

## 可能出现的问题

1. **SharedMemory 生命周期管理**：`shm.unlink()` 必须在所有进程关闭后才能执行。若某个子进程异常退出未 `shm.close()`，可能导致 `unlink` 失败或内存泄漏。
2. **slot_size 不足**：若 `payload_max_bytes(mode)` 计算不准或实际 payload 超过 `slot_size - 4`，`producer_shm_ring` 会抛出 `RuntimeError`。
3. **MPSC 写入竞争**：虽然 `write_lock` 保护了索引和写入操作，但多个生产者仍串行化写入，SharedMemory 的优势在 MPSC 下可能不如预期。
4. **Windows 共享内存命名**：`SharedMemory(name=shm_name)` 在 Windows 上依赖全局命名空间，若名称冲突（如同时运行多个 benchmark 实例）会导致不可预期行为。

## 基准结果（实测）

> 🟢 本节各表格中的耗时/吞吐量均为历史实测数据，无法从源码验证，需人工确认。

### 历史结果 - Windows SharedMemory 对比（时间未记录）

> 环境：Windows，Python 3.10，spawn 模式，COUNT=100,000，REPEAT=3，负载=int（8 字节），SLOT_COUNT=1024

#### SPSC（单生产者单消费者）

| 机制 | 平均耗时 | 吞吐量 | 胜出方 |
|------|----------|--------|--------|
| MPQueue | 1.281s | 78,066 items/s | — |
| SharedMemory ring | **0.878s** | **113,853 items/s** | ✅ **SharedMemory**（快 1.46x） |

#### MPSC（4 生产者 1 消费者）

| 机制 | 平均耗时 | 吞吐量 | 胜出方 |
|------|----------|--------|--------|
| MPQueue | **1.618s** | **61,787 items/s** | ✅ **MPQueue**（快 1.18x） |
| SharedMemory ring | 1.905s | 52,487 items/s | — |

#### SPMC（1 生产者 4 消费者）

| 机制 | 平均耗时 | 吞吐量 | 胜出方 |
|------|----------|--------|--------|
| MPQueue | 2.851s | 35,070 items/s | — |
| SharedMemory ring | **1.989s** | **50,277 items/s** | ✅ **SharedMemory**（快 1.43x） |

**关键结论**：
- **SPSC**：SharedMemory 优势明显，避免 pickle 序列化和内核态队列管理
- **MPSC**：SharedMemory 的 write_lock 成为瓶颈（4 个生产者串行写入），MPQueue 反而更快
- **SPMC**：SharedMemory 再次领先，多个消费者可并行读取不同 slot
- 策略建议：单生产者场景优先 SharedMemory；多生产者场景优先 MPQueue

### 2026/06/16 - Windows int 负载复测

> 环境：Windows，COUNT=100,000，REPEAT=3，`PAYLOAD_MODE=int`，`SLOT_COUNT=1024`

| 拓扑 | MPQueue | SharedMemory ring | 胜出方 |
|------|---------|-------------------|--------|
| SPSC | 0.8416s | **0.5979s** | SharedMemory（1.41x） |
| MPSC | 2.1374s | **1.0849s** | SharedMemory（1.97x） |
| SPMC | 3.1689s | **1.0666s** | SharedMemory（2.97x） |

**本轮补充结论**：
- 本轮三种拓扑里 `SharedMemory ring` 全部领先，连历史上曾落后的 MPSC 也反超了 `MPQueue`
- 当前机器上多消费者场景收益最大，SPMC 下 `SharedMemory` 吞吐量接近 `MPQueue` 的 3 倍
- 这说明共享内存实现对具体机器、Python 版本和系统负载相当敏感，保留历史结果做对照仍然有价值

## 运行方式

```bash
python bench/bench_mpqueue_vs_shared_memory.py
```

## 参数调整

### 修改测试规模与配置

在 `bench/bench_mpqueue_vs_shared_memory.py` 顶部调整：

```python
COUNT = 10_000       # 减少次数，快速验证
# COUNT = 1_000_000  # 大规模压测

REPEAT = 1           # 只跑 1 轮
# REPEAT = 5         # 增加轮次

PAYLOAD_MODE = "int"  # 负载类型: int / small / medium / large
SLOT_COUNT = 256     # 减少环形缓冲区槽位数
# SLOT_COUNT = 4096  # 增加槽位数，观察缓冲区大小对吞吐的影响
```

### 只测试特定拓扑

```python
TOPOLOGIES = [
    ("SPSC", 1, 1),     # 仅测试单生产者单消费者
    # ("MPSC", 4, 1),   # 跳过多生产者场景
    # ("SPMC", 1, 4),   # 跳过单生产者多消费者场景
]
```

修改后运行：

```bash
python bench/bench_mpqueue_vs_shared_memory.py
```

## 依赖

- `bench_utils.summarize`（同目录模块）
- Python 标准库：`multiprocessing`（`Queue`、`Lock`、`Semaphore`、`Value`、`Process`、`shared_memory`、`set_start_method`）、`struct`
