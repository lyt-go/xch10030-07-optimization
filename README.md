# 文物修复保护档案系统

文物修复师、检测分析师和保护规划师共同管理可移动文物的检测评估、修复方案和预防性保护记录，核验修复效果后按年度汇总保护成果报告。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/views/ExhibitionWorkflow.vue 开展与布展回执核对页
│   ├── src/api/exhibition.ts     展览布展示事务接口封装
│   ├── src/data/modules.ts              23个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/routers/exhibition.py 展览布展示事务接口（回执/批单/签回）
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   ├── app/services/exhibition_workflow.py 展览布展领域规则与承保核验
│   ├── app/store.py          持久化数据仓库（支持跨模块事务）
│   └── tests/                布展工作流回归测试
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
| 展品布展 | `exhibit_item` | 展品布展记录 | 展览名称、藏品编号、到场状态、回执编号 |
| 入场引导单 | `exhibit_guide` | 入场引导单 | 引导单号、领单组、签收结果 |
| 布展回执 | `exhibit_receipt` | 单件布展回执 | 原展位、保单编号、承保明细、签发时间 |
| 保险批单 | `insurance_endorsement` | 保险批单 | 批单号、来源回执、新旧保险金额与期限 |
| 外借管理 | `loan_out` | 借展档案 | 藏品编号、借用单位、借展项目 |
| 运输记录 | `transport_record` | 运输档案 | 运输任务、文物清单、运输方式 |
| 保险管理 | `insurance_policy` | 保单档案 | 关联文物、保险公司、保险金额 |
| 数字化项目 | `digitize_project` | 采集任务 | 关联藏品、采集方式、分辨率 |
| 技艺培训 | `skill_training` | 培训记录 | 培训主题、培训对象、培训讲师 |
| 学术成果 | `research_pub` | 研究成果 | 成果标题、研究领域、作者 |
| 年度报告 | `annual_report` | 保护年报 | 报告年份、保护项目、完成数量 |
| 设备校准 | `equipment_calib` | 计量档案 | 设备名称、设备型号、校准参数 |
| 标准管理 | `standard_reg` | 标准文献 | 标准编号、标准名称、发布机构 |

## 展览布展工作流

展览开展与承保按「单件藏品」推进，领域规则集中在
`backend/app/services/exhibition_workflow.py`，HTTP 入口在
`backend/app/routers/exhibition.py`，可视化页在
`frontend/src/views/ExhibitionWorkflow.vue`（导航「开展与布展回执」）。

- 展品依次经过「未到场 → 已到场 → 已签收 → 已布展」，入场引导单由策展人发放给外场安装组并交回签收。
- 单件布展回执只在「已到展 + 签收相符 + 签发时刻存在有效承保」时签发；
  有效承保 = 保单状态为「已投保/保障中」且保险期限覆盖签发日期。
- 回执保存原展位和承保明细的快照；之后的保险改批只写新批单并更新保单，不改写历史回执。
- 布展名单只由已签发回执汇总而来，展览「开始布展」在没有已签发回执时会被拒绝。
- 保险改批与安装组签回支持同一事务提交：任一侧校验失败，两者都不落库。

相关接口：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/exhibition/items?exhibit_name=` | 展品台账（到场、当前承保、引导单、回执） |
| GET | `/api/exhibition/roster?exhibit_name=` | 布展名单 |
| GET | `/api/exhibition/coverage-audit?artifact_code=&exhibit_name=` | 回执签发承保与之后批单并排核对 |
| GET | `/api/exhibition/guides/{引导单号}` | 旧引导单 + 签收 + 当前有效承保 + 布展凭据 |
| GET | `/api/exhibition/receipts/{回执编号}` | 调阅已签发回执（只读快照） |
| POST | `/api/exhibition/receipts` | 签发单件布展回执 |
| POST | `/api/exhibition/guides/{引导单号}/signback` | 安装组凭旧引导单签回并取得布展凭据 |
| POST | `/api/exhibition/endorsements` | 保险改批（可设 `险期无效: true`） |
| POST | `/api/exhibition/endorsements/signback` | 保险改批与安装组签回同时提交 |

后端回归测试：

```bash
cd backend && .venv/bin/python -m unittest discover -s tests -v
```

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
