# 案例归因台

本地文本分类模型根据标注案例判断问题归属类别，展示判断依据，并将低置信度预测交给人工复核。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/TakeoverConsole.vue    人工接管台（凭据/领取/决定/迟到回包/回查）
│   ├── src/data/modules.ts              业务模块配置（含接管两个新模块）
│   ├── src/api/              统一请求封装与接管专用接口
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/takeover.py  人工接管专用编排接口 /api/takeover/*
│   ├── app/services/takeover.py    无候选接管领域编排（状态流转只在此处）
│   ├── app/services/takeover_voucher.py  不可归类凭据模块
│   ├── app/services/model_receipt.py     模型回执（含迟到回包）模块
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   ├── app/store.py          内存数据仓库与示例数据
│   └── tests/                接管全链路与并发互斥验收脚本
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 案例登记 | `case` | 案例 | 案例描述、收集渠道、收件日期 |
| 分类树 | `category` | 类别 | 类别名称、父级类别、判定说明 |
| 标注样本 | `annotation` | 标注样本 | 案例编号、标注类别、标注人员 |
| 模型版本 | `model` | 模型版本 | 版本号、训练日期、训练样本数 |
| 预测结果 | `prediction` | 预测结果 | 案例编号、预测类别、置信度 |
| 置信度规则 | `confidence` | 置信度规则 | 规则名称、最低阈值、适用类别 |
| 人工复核 | `review` | 人工复核 | 预测编号、复核人员、复核意见 |
| 纠错反馈 | `feedback` | 纠错反馈 | 预测编号、错误说明、正确类别 |
| 性能指标 | `metric` | 性能指标 | 指标名称、当前值、基线值 |
| 实体提取 | `entity` | 实体提取 | 案例编号、实体名称、实体类型 |
| 关键词映射 | `keyword` | 关键词映射 | 关键词、映射类别、权重系数 |
| 批量处理 | `batch` | 批量处理 | 任务名称、案例数量、开始时间 |
| 数据来源 | `source` | 数据来源 | 来源名称、来源类型、接入方式 |
| 导出报告 | `export` | 导出报告 | 报告名称、时间范围、包含类别 |
| 审计追踪 | `audit` | 审计追踪 | 操作时间、操作类型、操作人员 |
| 阈值配置 | `threshold` | 阈值配置 | 配置名称、阈值参数、生效范围 |
| 重训触发 | `retrain` | 重训触发 | 触发原因、触发时间、新增样本数 |
| 对比视图 | `comparison` | 对比视图 | 对比名称、版本A、版本B |
| 标签建议 | `tag` | 标签建议 | 案例编号、建议标签、关联案例 |
| 超时提醒 | `overdue` | 超时提醒 | 案例编号、超时时长、提醒次数 |
| 不可归类凭据 | `takeover_voucher` | 不可归类凭据 | 案例编号、无候选原因、推理尝试号、领取人、决定类别、纠错凭证 |
| 模型回执 | `model_receipt` | 模型回执 | 回执编号、推理尝试号、回包状态、候选类别、是否采纳 |

## 无有效候选的人工接管

模型给不出有效候选（**服务失败、类别为空、回包中断**）时走独立接管链路，
入口在侧边栏「人工接管台」（`/takeover`），状态流转全部位于
`backend/app/services/takeover.py`，路由层只接收参数：

1. **发起预测** `POST /api/takeover/predictions`：每次推理先落一张模型回执
   （`model_receipt`，含推理尝试号与原始报文）；无有效候选时再生成不可归类凭据
   （`takeover_voucher`），凭据保留失败原因、原推理尝试号与原回执编号。
2. **待办** `GET /api/takeover/todos`：待处理/已领取凭据首屏即展示无有效候选原因。
3. **专员领取** `POST /api/takeover/vouchers/{id}/claim`：同一凭据只能被领取一次，
   领取人、领取时间与模型原因写入受理证据（SQLite `BEGIN IMMEDIATE` 串行化并发请求）。
4. **离线决定** `POST /api/takeover/vouchers/{id}/decision`：领取后填写最终类别，
   形成本案例唯一有效分类；重复决定、越权决定均被拒绝。
5. **迟到回包** `POST /api/takeover/vouchers/{id}/late-receipt`：人工领取后到达的
   模型回包生成新推理尝试号（凭据仍指向首尝试号），可按尝试号永久回查；
   有效分类已存在时只登记并标记「未采纳」，不覆盖既有分类。
6. **交回纠错** `POST /api/takeover/vouchers/{id}/handback`：从实际采纳的决定接续
   生成纠错反馈（`feedback`），重复交回幂等复用同一凭证，受理证据随凭证保留。
7. **全链路回查** `GET /api/takeover/vouchers/{id}/trace` 与
   `GET /api/takeover/receipts/by-attempt/{attempt_no}`：
   原始推理、领取事实、所有回执（含迟到回包）、未采纳材料、纠错凭证一次查全。

一条案例最终仅保留一个可用于纠错的分类结果。验收脚本位于 `backend/tests/`：

```bash
# 先启动后端，再运行（python -I 隔离模式，不加载工作目录模块）
.venv/bin/python -I tests/test_takeover_flow.py http://127.0.0.1:8000
.venv/bin/python -I tests/test_takeover_race.py   http://127.0.0.1:8000
```

`test_takeover_race.py` 用 10 路并发验证领取与决定的互斥：恰好一次领取成功、
恰好一个决定生效。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
