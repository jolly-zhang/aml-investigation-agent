# AML 预警智能调查 Agent

基于 ReAct 循环与流式界面的金融合规智能体：调查员选定一笔预警后，Agent 自行调取档案、流水与制裁名单，把「思考—行动—观察」实时摊开，并给出可追溯的升级或关闭建议。

本仓库是可运行的调查工作台原型。数据全部为虚构演示数据，不连接真实客户、真实交易或外部制裁名单。Agent 只组装证据并给出建议，不执行分诊，也不关闭预警。

## 核心亮点

- **原生 Function Calling，无 Agent 框架。** 工具模式、`tool_choice: required` 和多轮消息都在 `backend/app/agent.py` 里直接对接 OpenAI 兼容的 `/chat/completions`。依赖只有 FastAPI、httpx 与 asyncpg，没有 LangChain 一类运行时。
- **SSE 结构化事件流。** `POST /investigate` 以 `text/event-stream` 推送 `investigation_start`、`step_start`、`tool_result`、`conclusion`、`error`，长等待期间另发 `heartbeat`。前端按事件增量渲染思考、工具入参和观察结果，而不是等整段调查结束再一次性展示。
- **带哈希链的 PDF 调查记录。** 每个事件以 `SHA-256(prev_hash + seq + 规范化 JSON)` 链接上一条，摘要写入 `step_events`。导出的 PDF 附有序号、事件类型与 `event_hash`；改动任一已落库事件，后续哈希即对不上。同一份记录也可导出 JSON。
- **针对长上下文幻觉的清洗与兜底。** 回灌给模型的工具结果会截断到约 1200 字符，并优先保留证据序号；序号缩短为 `s2:1` 这种短引用，避免模型复述调查编号。结论只能经 `submit_final_conclusion` 提交，后端校验决策取值、理由长度，以及每条主张引用的证据必须来自本轮真实工具结果。校验失败会把错误回灌给模型；连续不调用工具、同一工具连续失败或超过最大步数时，调查以明确终态结束。种子数据里的预期结论不会进入工具返回。

## 技术栈

| 层 | 选型 |
| --- | --- |
| 前端 | Next.js 15（App Router）、React 19、Tailwind CSS 4 |
| BFF | `app/api/[...path]`，把页面请求原样代理到后端，并关闭 SSE 缓冲 |
| 后端 | FastAPI、Uvicorn、httpx、Pydantic Settings |
| 数据 | PostgreSQL 16、asyncpg |
| 运行 | Docker Compose（仅数据库）、Makefile |
| 模型 | 任意提供 Chat Completions 与 tools 的 OpenAI 兼容端点 |

调查工具固定为五项：`get_alert_detail`、`query_kyc`、`query_transactions`、`check_sanctions`、`submit_final_conclusion`。提交结论前至少要调用过三个不同的数据工具。

## 系统架构

```mermaid
flowchart LR
  UI["Next.js 调查台<br/>:3000"] --> BFF["BFF 代理<br/>/api/*"]
  BFF --> API["FastAPI<br/>:8000"]
  API --> DB[("PostgreSQL 16<br/>:5432")]
  API --> LLM["OpenAI 兼容<br/>Chat Completions"]
```

页面只请求同源的 `/api/alerts`、`/api/investigate` 和 `/api/investigations/{id}/export`。BFF 按 `NEXT_PUBLIC_API_BASE` 转发到 FastAPI，并保持 SSE 响应体不被缓冲。FastAPI 负责单飞锁（同时只允许一路调查）、ReAct 循环、事件落库和报告渲染。业务数据与审计链都在 PostgreSQL：客户档案、预警、流水、制裁名单，以及 `investigations` / `step_events`。

## 快速启动

需要 Docker、Python 3.10+ 和 Node.js 18.18+。以下命令均在仓库根目录 `aml-agent/` 执行。

### 1. 配置环境变量

```bash
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env.local
```

后端 `backend/.env`：

| 变量 | 说明 |
| --- | --- |
| `LLM_API_KEY` | 模型服务的 API Key，必填 |
| `LLM_BASE_URL` | OpenAI 兼容根地址，例如 `https://api.openai.com/v1`。地址中含 `deepseek` 时会打开该服务的思考模式 |
| `LLM_MODEL` | 模型名，必填，且需支持 tools |
| `LLM_TIMEOUT_SEC` | 单次补全超时，默认 `20` |
| `LLM_TEMPERATURE` | 默认 `0` |
| `AGENT_MAX_STEPS` | 工具步数上限，默认 `6` |
| `DATABASE_URL` | 默认 `postgresql://aml:aml@localhost:5432/aml` |
| `FASTAPI_PORT` | 默认 `8000` |
| `DEBUG_DIRECT_API` | 默认 `false`。仅在需要浏览器跨域直连后端时设为 `true`；正常演示走 BFF |

前端 `frontend/.env.local`：

| 变量 | 说明 |
| --- | --- |
| `NEXT_PUBLIC_API_BASE` | FastAPI 地址，默认 `http://localhost:8000` |

缺 `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL` 或 `DATABASE_URL` 时，后端会在启动阶段退出。

### 2. 用 Docker 启动 PostgreSQL 并灌入演示数据

```bash
docker compose up -d --wait
```

等价命令是 `make up`。Compose 使用 `postgres:16`，账号、密码和库名都是 `aml`，端口 `5432`。数据卷为空时，官方镜像会执行 `backend/seed/init.sql`，建表并写入五笔预警、对应 KYC、流水和一份虚构制裁名单。卷里已经有数据时，再次 `up` 不会重灌。

需要清空后按种子重建：

```bash
make reset-db
```

这会执行 `docker compose down -v`，然后重新启动并等待数据库可连接。在已有库上再跑一遍幂等种子用 `make seed`。

### 3. 启动 FastAPI

```bash
python3 -m venv backend/.venv
backend/.venv/bin/pip install -r backend/requirements.txt
cd backend && .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

或在装好依赖后于另一终端执行 `make backend`。可用 `GET http://127.0.0.1:8000/health` 确认数据库与模型端点。

### 4. 启动 Next.js

```bash
cd frontend && npm install && npm run dev
```

或执行 `make frontend`。浏览器打开 [http://localhost:3000](http://localhost:3000)。`make install` 会一次装好后端虚拟环境与前端依赖。

从左侧队列点选预警并发起调查。同一时间只跑一路调查；第二路会收到「已有调查进行中」。完成后可在页内导出 PDF，对应 `GET /api/investigations/{investigation_id}/export?format=pdf`（`format=json` 为同一份审计记录）。

## 演示与展示

![预警队列](docs/screenshot-queue.png)

![调查轨迹](docs/screenshot-timeline.png)

![证据与结论](docs/screenshot-evidence.png)

[点击查看导出的 PDF 报告](docs/sample-report.pdf)

界面分为预警队列、决策轨迹和证据面板。轨迹按 SSE 事件展开本步要核对的问题、实际调用的工具和返回摘要；证据面板按主张中的序号回链到原始字段。PDF 含调查概要、结论理由、主张与证据、决策轨迹，以及审计哈希附录，页脚标明「虚构演示数据」。

## 目录

```text
aml-agent/
├── docker-compose.yml          # PostgreSQL 16 与初始化挂载
├── Makefile
├── backend/
│   ├── app/agent.py            # ReAct 循环与结论校验
│   ├── app/tools.py            # 四个只读数据工具
│   ├── app/events.py           # SSE、哈希链、回灌截断
│   ├── app/pdf_report.py       # 调查记录 PDF
│   ├── app/main.py             # HTTP 与导出
│   └── seed/init.sql           # 表结构与演示数据
└── frontend/
    └── app/api/[...path]/      # BFF
```

## 说明

演示名单上的 “OFAC”“UN”“EU” 只是界面字段，匹配发生在本地 `sanctions_list.match_key`，忽略大小写、空格和标点。PDF 需要系统中的中文字体（macOS 的 Arial Unicode，或 Linux 上的 Noto Sans CJK）；找不到字体会使导出返回 500。
