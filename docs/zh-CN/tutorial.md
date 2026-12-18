# 教程（Tutorial）：构建一个图片爬虫

> 📅 最后更新日期: 2026/12/18

本教程将通过一个完整的实战项目——**百度图片爬虫**，带你从零开始学习 CelestialFlow 的使用。

## 项目目标

爬取百度图片搜索结果，下载指定关键词的图片到本地。我们将学习如何：
1. 分析任务流程并拆解
2. 编写各阶段的处理函数
3. 组装任务图并运行
4. 通过日志、观察者与状态快照监控执行状态

---

## 第一步：任务分析与拆解

在开始编码前，我们需要分析爬虫的执行流程：

```
用户输入关键词 → 搜索页面 → 解析图片列表 → 下载图片 → 保存文件
```

### 任务层级设计

| 层级 | 功能 | 输入 | 输出 |
|------|------|------|------|
| **Layer 1: 搜索** | 获取搜索结果页面 | 关键词 | 页面 HTML |
| **Layer 2: 解析** | 提取图片 URL 列表 | HTML | 图片 URL 列表 |
| **Layer 3: 下载** | 下载图片内容 | 图片 URL | 图片二进制数据 |
| **Layer 4: 存储** | 保存到本地 | 图片数据 | 文件路径 |

### 任务图结构

```mermaid
flowchart LR
    subgraph TG[图片爬虫任务图]
        direction LR
        
        S1[搜索页面]
        S2[解析图片]
        S3[下载图片]
        S4[存储文件]
        
        S1 --> S2
        S2 --> S3
        S3 --> S4
    end
    
    style TG fill:#e8f2ff,stroke:#6b93d6,stroke-width:2px
    classDef blueNode fill:#ffffff,stroke:#6b93d6,rx:6px,ry:6px;
    class S1,S2,S3,S4 blueNode;
```

---

## 第二步：编写处理函数

我们先编写各个阶段的处理函数，并单独测试验证。

### 2.1 搜索页面

```python
import requests
from urllib.parse import quote


def search_images(keyword: str) -> str:
    """
    根据关键词搜索百度图片，返回页面 HTML。

    :param keyword: 搜索关键词
    :return: 页面 HTML 内容
    """
    url = f"https://image.baidu.com/search/index?tn=baiduimage&word={quote(keyword)}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    response = requests.get(url, headers=headers, timeout=10)
    response.raise_for_status()
    return response.text


# 单独测试
if __name__ == "__main__":
    html = search_images("猫咪")
    print(f"获取到 {len(html)} 字符的 HTML")
```

### 2.2 解析图片 URL

```python
import re
import json


def parse_image_urls(html: str) -> list[str]:
    """
    从 HTML 中解析图片 URL 列表。

    :param html: 页面 HTML
    :return: 图片 URL 列表
    """
    # 百度图片的数据嵌入在 JavaScript 中
    pattern = r'"hoverURL":"(https?://[^"]+)"'
    urls = re.findall(pattern, html)
    # 处理转义字符
    urls = [url.replace("\\/", "/") for url in urls]
    return urls[:20]  # 限制数量


# 单独测试
if __name__ == "__main__":
    html = search_images("猫咪")
    urls = parse_image_urls(html)
    print(f"解析到 {len(urls)} 个图片 URL")
    for url in urls[:3]:
        print(f"  - {url}")
```

### 2.3 下载图片

```python
import time


def download_image(url: str) -> bytes | None:
    """
    下载图片内容。

    :param url: 图片 URL
    :return: 图片二进制数据，失败返回 None
    """
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://image.baidu.com/",
    }
    try:
        response = requests.get(url, headers=headers, timeout=15)
        response.raise_for_status()
        return response.content
    except Exception as e:
        print(f"下载失败: {url}, 错误: {e}")
        return None


# 单独测试
if __name__ == "__main__":
    html = search_images("猫咪")
    urls = parse_image_urls(html)
    if urls:
        data = download_image(urls[0])
        if data:
            print(f"下载成功，大小: {len(data)} 字节")
```

### 2.4 存储文件

```python
import os
import hashlib


def save_image(image_data: bytes, keyword: str) -> str:
    """
    保存图片到本地。

    :param image_data: 图片二进制数据
    :param keyword: 关键词（用于创建目录）
    :return: 保存的文件路径
    """
    # 创建目录
    save_dir = os.path.join("images", keyword)
    os.makedirs(save_dir, exist_ok=True)

    # 使用数据哈希作为文件名
    file_hash = hashlib.md5(image_data).hexdigest()[:12]
    file_path = os.path.join(save_dir, f"{file_hash}.jpg")

    # 避免重复下载
    if not os.path.exists(file_path):
        with open(file_path, "wb") as f:
            f.write(image_data)

    return file_path


# 单独测试
if __name__ == "__main__":
    html = search_images("猫咪")
    urls = parse_image_urls(html)
    if urls:
        data = download_image(urls[0])
        if data:
            path = save_image(data, "猫咪")
            print(f"保存成功: {path}")
```

---

## 第三步：组装任务图

处理函数验证无误后，我们将它们分配到各自的 `TaskExecutor`，然后用 `TaskGraph` 组织结构。

### 3.1 创建节点

```python
from celestialflow import TaskExecutor, TaskSplitter


def split_image_urls(html: str) -> tuple[str, ...]:
    """将 HTML 解析为多个图片 URL 任务。"""
    urls = parse_image_urls(html)
    print(f"解析到 {len(urls)} 个图片 URL")
    return tuple(urls)


# 搜索阶段：输入关键词，输出 HTML
stage_search = TaskExecutor(
    "搜索页面",
    func=search_images,
    execution_mode="serial",  # 只有一个关键词，串行即可
    max_retries=2,
)

# 解析阶段：输入 HTML，输出多个图片 URL（TaskSplitter 会把可迭代结果逐个分发到下游）
stage_parse = TaskSplitter("解析图片", split_image_urls)

# 下载阶段：输入 URL，输出图片数据
stage_download = TaskExecutor(
    "下载图片",
    func=download_image,
    execution_mode="thread",  # 网络IO密集，使用线程池
    max_workers=10,  # 并发下载10张
    max_retries=3,
)

# 存储阶段：输入图片数据，输出文件路径
stage_save = TaskExecutor(
    "存储文件",
    func=lambda data: save_image(data, "猫咪") if data else None,
    execution_mode="serial",
)
```

### 3.2 构建任务图

```python
from celestialflow import TaskGraph

# 创建任务图
graph = TaskGraph(name="ImageCrawler", graph_mode="thread")

# 设置节点
graph.set_nodes(nodes=[stage_search, stage_parse, stage_download, stage_save])

# 设置节点间的连接关系
graph.connect([stage_search], [stage_parse])
graph.connect([stage_parse], [stage_download])
graph.connect([stage_download], [stage_save])
```

### 3.3 启用状态上报（可选）

上报通过运行入口的 `report` 参数显式启用。构造 `ReportConfig` 即表示启用；不传 `report`（或传 `None`）则完全关闭上报：

```python
from celestialflow import ReportConfig

report = ReportConfig("http://127.0.0.1:5005")
```

主仓当前已不再内置 Web 服务。如果你有独立部署的 `celestialflow-web` 项目或自定义 HTTP 服务，可以在运行任务图时把该配置传给 `graph.run(..., report=report)`；否则可以直接跳过这一段。`ReportConfig` 只接受 `http` / `https` 地址，末尾的 `/` 会被自动去掉。

### 3.4 运行任务图

```python
# 准备初始任务
init_tasks = {stage_search.get_name(): ["猫咪", "小狗", "风景"]}

# 启动（需要上报时传入 report=report；不上报则省略该参数）
print("开始爬取图片...")
graph.run(init_tasks)
```

---

## 第四步：完整代码

将所有代码整合到一个文件中：

```python
# crawler.py
import os
import re
import hashlib
import requests
from urllib.parse import quote

from celestialflow import (
    ReportConfig,
    TaskExecutor,
    TaskSplitter,
    TaskGraph,
)

# ========== 处理函数 ==========


def search_images(keyword: str) -> str:
    """搜索百度图片。"""
    url = f"https://image.baidu.com/search/index?tn=baiduimage&word={quote(keyword)}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
    }
    response = requests.get(url, headers=headers, timeout=10)
    response.raise_for_status()
    return response.text


def parse_image_urls(html: str) -> list[str]:
    """解析图片 URL。"""
    pattern = r'"hoverURL":"(https?://[^"]+)"'
    urls = re.findall(pattern, html)
    return [url.replace("\\/", "/") for url in urls][:20]


def download_image(url: str) -> bytes | None:
    """下载图片。"""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Referer": "https://image.baidu.com/",
    }
    try:
        response = requests.get(url, headers=headers, timeout=15)
        response.raise_for_status()
        return response.content
    except Exception:
        return None


def save_image(image_data: bytes, keyword: str) -> str | None:
    """保存图片。"""
    if not image_data:
        return None
    save_dir = os.path.join("images", keyword)
    os.makedirs(save_dir, exist_ok=True)
    file_hash = hashlib.md5(image_data).hexdigest()[:12]
    file_path = os.path.join(save_dir, f"{file_hash}.jpg")
    if not os.path.exists(file_path):
        with open(file_path, "wb") as f:
            f.write(image_data)
    return file_path


# ========== 拆分函数 ==========


def split_image_urls(html: str) -> tuple[str, ...]:
    """将 HTML 解析为多个图片 URL 任务。"""
    urls = parse_image_urls(html)
    print(f"解析到 {len(urls)} 个图片 URL")
    return tuple(urls)


# ========== 构建任务图 ==========


def build_crawler_graph(keyword: str) -> TaskGraph:
    """构建爬虫任务图。"""

    # 创建节点
    stage_search = TaskExecutor(
        "搜索页面",
        func=search_images,
        execution_mode="serial",
        max_retries=2,
    )

    stage_parse = TaskSplitter("解析图片", split_image_urls)

    stage_download = TaskExecutor(
        "下载图片",
        func=download_image,
        execution_mode="thread",
        max_workers=10,
        max_retries=3,
    )

    # 使用闭包传递 keyword
    stage_save = TaskExecutor(
        "存储文件",
        func=lambda data: save_image(data, keyword),
        execution_mode="serial",
    )

    # 设置连接
    graph = TaskGraph(name="ImageCrawler", graph_mode="thread")
    graph.set_nodes(nodes=[stage_search, stage_parse, stage_download, stage_save])
    graph.connect([stage_search], [stage_parse])
    graph.connect([stage_parse], [stage_download])
    graph.connect([stage_download], [stage_save])

    return graph


# ========== 主程序 ==========

if __name__ == "__main__":
    # 配置
    KEYWORDS = ["猫咪", "小狗", "风景"]

    # 构建图
    graph = build_crawler_graph(KEYWORDS[0])

    # 运行（运行入口会自动注册指标观察者）
    # 需要上报时改为：
    # graph.run({"搜索页面": KEYWORDS}, report=ReportConfig("http://127.0.0.1:5005"))
    print("开始爬取图片...")
    graph.run({"搜索页面": KEYWORDS})

    # 统计：通过 get_metrics() 获取指标只读视图
    print(f"\n爬取完成!")
    metrics = graph.get_metrics()
    assert metrics is not None
    result = metrics.get_node_metrics("存储文件")
    assert result is not None
    print(f"成功: {result.succeeded}")
    print(f"失败: {result.failed}")
```

---

## 第五步：运行与调试

### 5.1 运行爬虫

```bash
# 运行爬虫
python crawler.py
```

### 5.2 查看运行状态

运行过程中，你可以通过日志、观察者或图查询接口查看：

1. **节点处理进度**：框架在运行入口自动注册 `MetricsObserver`；运行期间或结束后通过 `graph.get_metrics()` / `node.get_metrics()` 获取只读指标视图（尚未开始运行时返回 `None`），再调用 `get_node_metrics(节点名)` 或 `get_graph_metrics()` 读取成功、失败、跳过、执行中（`running`）与待处理统计
2. **图结构信息**：通过 `graph.get_nodes()`、`graph.get_edges()`、`graph.get_node_meta()`、`graph.get_layers()` 查看
3. **错误信息**：下载失败的图片 URL 和异常日志
4. **任务注入**：通过 `node.put_task()` 继续注入新的关键词，或 `node.put_signal()` 注入终止信号

### 5.3 查看结果

```bash
# 查看下载的图片
ls images/猫咪/
ls images/小狗/
ls images/风景/
```

---

## 扩展：动态任务注入

你也可以通过代码动态注入新的关键词：

```python
# 或通过代码注入
from celestialflow import TerminationSignal

# 注入新关键词
for keyword in ["汽车", "美食"]:
    stage_search.put_task(keyword)

# 注入终止信号（停止爬取）
stage_search.put_signal()
```

---

## 总结

本教程展示了 CelestialFlow 的完整使用流程：

1. **任务分析**: 将复杂任务拆解为独立的层级
2. **函数编写**: 为每个层级编写处理函数并单独测试
3. **节点创建**: 将函数包装为 `TaskExecutor`
4. **图组装**: 用 `TaskGraph` 组织节点关系
5. **监控运行**: 通过日志、观察者与状态快照观察执行状态

### 关键概念回顾

| 概念 | 说明 |
|------|------|
| `TaskExecutor` | 任务节点，包装处理函数 |
| `TaskSplitter` | 分裂器，将一个任务拆分为多个 |
| `TaskGraph` | 任务图，组织节点关系和执行流程 |
| `graph_mode` | 图运行模式（serial/thread/async） |
| `execution_mode` | 节点内部执行模式（serial/thread/async） |

### 下一步

- 尝试使用 `TaskRouter` 实现条件分发
- 参考 `demo/demo_redis.py`，了解如何用普通 `TaskExecutor` 接入 Redis / Go Worker 协作
- 阅读其他 [API 参考](https://github.com/Mr-xiaotian/CelestialFlow/blob/main/docs/zh-CN/src/node/core_node.md) 了解更多功能

