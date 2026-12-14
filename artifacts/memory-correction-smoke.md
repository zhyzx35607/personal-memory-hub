# 记忆更正真实服务冒烟记录

- 执行时间（UTC）：`2026-12-14T02:45:15+00:00`。
使用临时 SQLite 数据库和纯虚构资料；先经 CLI 创建记录，再通过真实 HTTP 服务搜索和更正。服务停止、重启后再次查询。临时数据库已在脚本结束时清理。

- 调用入口：`memory-hub serve --host 127.0.0.1 --port 33781 --db <临时数据库>`。
- 服务进程：首次 PID `2595557`，重启后 PID `2595589`（进程不同）。
- 记录编号：`1`（从实际创建响应中提取，不依赖固定编号）。
- 判定：更正入口响应正文为新内容；更正前旧词命中原文，更正后及重启后旧词均返回 `[]`，新词均命中同一编号及新正文。

## 实际调用与响应

### 1. 创建虚构原记录

- 请求：`python -m memory_hub --db <临时数据库> --json add "Fictional moonstone observatory calibration location is ambervault."`
- 响应验证字段：
  ```json
  {
    "id": 1,
    "content": "Fictional moonstone observatory calibration location is ambervault."
  }
  ```

### 2. 首次搜索旧表述

- 请求：`GET /api/search?q=ambervault&limit=20`
- HTTP 状态：`200`
- 响应验证字段：
  ```json
  [
    {
      "id": 1,
      "content": "Fictional moonstone observatory calibration location is ambervault."
    }
  ]
  ```

### 3. 更正原记录

- 请求：`POST /api/records/1`
- 请求正文：`{"content": "Fictional moonstone observatory calibration location is cobaltvault."}`
- HTTP 状态：`200`
- 响应验证字段：
  ```json
  {
    "id": 1,
    "content": "Fictional moonstone observatory calibration location is cobaltvault."
  }
  ```

### 4. 更正后搜索旧表述

- 请求：`GET /api/search?q=ambervault&limit=20`
- HTTP 状态：`200`
- 响应验证字段：
  ```json
  []
  ```

### 5. 更正后搜索新表述

- 请求：`GET /api/search?q=cobaltvault&limit=20`
- HTTP 状态：`200`
- 响应验证字段：
  ```json
  [
    {
      "id": 1,
      "content": "Fictional moonstone observatory calibration location is cobaltvault."
    }
  ]
  ```

### 6. 服务重启后读取原记录

- 请求：`GET /api/records/1`
- HTTP 状态：`200`
- 响应验证字段：
  ```json
  {
    "id": 1,
    "content": "Fictional moonstone observatory calibration location is cobaltvault."
  }
  ```

### 7. 服务重启后搜索旧表述

- 请求：`GET /api/search?q=ambervault&limit=20`
- HTTP 状态：`200`
- 响应验证字段：
  ```json
  []
  ```

### 8. 服务重启后搜索新表述

- 请求：`GET /api/search?q=cobaltvault&limit=20`
- HTTP 状态：`200`
- 响应验证字段：
  ```json
  [
    {
      "id": 1,
      "content": "Fictional moonstone observatory calibration location is cobaltvault."
    }
  ]
  ```
