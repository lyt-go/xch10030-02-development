# 文物修复保护档案系统

文物修复师、检测分析师和保护规划师共同管理可移动文物的检测评估、修复方案和预防性保护记录，核验修复效果后按年度汇总保护成果报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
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
| 文物登记 | `artifact_register` | 藏品档案 | 藏品编号、藏品名称、年代 |
| 病害评估 | `damage_assess` | 评估记录 | 关联藏品、病害类型、病害程度 |
| 材料分析 | `material_analysis` | 分析报告 | 分析样品、分析方法、成分结果 |
| 修复方案 | `restore_plan` | 方案文档 | 关联藏品、修复目标、修复工艺 |
| 修复实施 | `restore_process` | 实施记录 | 关联方案、操作步骤、使用材料 |
| 修复验收 | `restore_accept` | 验收记录 | 关联方案、验收项目、验收标准 |
| 环境监控 | `env_monitor` | 环境记录 | 监测区域、温度、湿度 |
| 虫霉防治 | `pest_control` | 防治记录 | 监测区域、虫害种类、霉变程度 |
| 展览筹划 | `exhibit_plan` | 展览项目 | 展览名称、展览主题、借展文物 |
| 外借管理 | `loan_out` | 借展档案 | 藏品编号、借用单位、借展项目 |
| 运输记录 | `transport_record` | 运输档案 | 运输任务、文物清单、运输方式 |
| 保险管理 | `insurance_policy` | 保单档案 | 关联文物、保险公司、保险金额 |
| 数字化项目 | `digitize_project` | 采集任务 | 关联藏品、采集方式、分辨率 |
| 技艺培训 | `skill_training` | 培训记录 | 培训主题、培训对象、培训讲师 |
| 学术成果 | `research_pub` | 研究成果 | 成果标题、研究领域、作者 |
| 年度报告 | `annual_report` | 保护年报 | 报告年份、保护项目、完成数量 |
| 设备校准 | `equipment_calib` | 计量档案 | 设备名称、设备型号、校准参数 |
| 标准管理 | `standard_reg` | 标准文献 | 标准编号、标准名称、发布机构 |

## 高湿巡查派工

高湿告警缺少可供领班排班的区域对照图时，从 `/patrol`（或 `/api/patrol`）使用巡查派工工作台：

- **告警区域对照图**：`GET /api/patrol/alerts/{id}/zone-map` 按告警时段列出可圈选巡查点、
  各点实际暴露藏品，以及仅凭当前展厅位置但不进入巡查组的藏品。
- **签出派工单**：`POST /api/patrol/dispatches` 只接受告警展厅内、签发时段内的巡查点；
  受告警「本轮上限」约束（A 厅只够本班一趟）。签发监测点与起止时间固化在单据上，
  `GET /api/patrol/dispatches/{id}` 可随时回查。
- **现场核对**：`GET /api/patrol/dispatches/{id}/execution-check?person=甲` 返回能否执行、
  哪些对象需交接。搬移回执迟到用 `POST /api/patrol/receipts/{id}/supplement` 补传。
- **交接冲突**：甲提交 `.../requests/resume`、乙提交 `.../requests/takeover`，
  `POST /api/patrol/dispatches/{id}/resolve` 按厅分工裁决；同一派工单不拆单。
- **复查结果**：`POST /api/patrol/results` 同一展柜、同一段告警多人跟进时只合并到一份
  待提交结果，重复提交会被拒绝。
- **虫霉防治**：`GET /api/patrol/pest-workbench` 给出谁可领取本轮巡查、需核对实际暴露的
  藏品、B 厅有效结果数；`POST /api/patrol/pest-claims` 每轮只允许一人领取唯一执行资格。
- **审计**：`GET /api/patrol/audit` 回查每次签发、补传、交接、领取所用的监测点与起止时间。

业务规则集中在 `backend/app/services/patrol.py`，数据表随 `app/seed.py` 初始化。

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
