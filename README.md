# 功率半导体器件参数采集、清洗入库与可视化校验平台

面向射频电源及电力电子功率器件选型与测试分析场景的**全栈数据采集与参数校验平台**：覆盖公开英文器件资料采集与合规审计、`Decimal` 高精度单位换算与逻辑校验、SQLite 幂等 `UPSERT` 存储与参数变更历史追踪、FastAPI 接口封装、前端交互可视化，以及与 45 颗实测功率器件 135 条 V-I 特性曲线的联动校验。

> 详细验收报告见：[docs/DEVICE_CRAWLER_REPORT.md](docs/DEVICE_CRAWLER_REPORT.md) | 阶段一数据与规则说明见：[docs/stage1.md](docs/stage1.md)

---

## 核心特性

1. **合规采集与离线可复现管线（`crawler/`）**
   - 在线模式（`--mode live`）强制先审计 `robots.txt`；遇 HTTP `403` 自动熔断停爬并落盘原始响应与审计 JSON（[logs/robots_audit.json](logs/robots_audit.json)），绝不违规强爬。
   - 索引重放模式（`--mode indexed`）支持离线确定性重解析 39 款东芝功率 MOSFET 公开索引摘录，字段提取覆盖 8 项核心电气参数（共 312 条参数记录，完整率 100%，逻辑校验通过率 100%，阈值倒置 0 条）。
2. **高精度数据清洗与单位归一化（`crawler/cleaner.py`）**
   - 基于 `Decimal` 解析并统一单位（如 `18 mΩ → 0.018 Ω`、`820 mΩ → 0.82 Ω`），按 `V / A / W / Ω / pF / nC` 标准落库，消除浮点尾差，并区分「缺失值」与「未提供测试条件」，不做无依据均值填补。
3. **SQLite 幂等入库与历史追踪（`database/db_manager.py`）**
   - 5 张规范表（`devices`、`device_parameters`、`parameter_history`、`crawl_logs`、`test_records`），制造商+型号联合唯一、器件+参数名联合唯一；重复 `UPSERT` 零冗余、无虚假历史记录。
4. **FastAPI 后端封装与并发保护（`backend/`）**
   - 4 组路由模块（`/api/devices`、`/api/crawler`、`/api/analysis`、`/api/export`），支持关键词/封装/耐压区间筛选与分页排序、CSV 导出、单进程互斥锁防并发重入（409 冲突保护）、以及实时参数比对（`/api/analysis/parameter-check`）。
5. **与实测波形联动校验及自动化验收（`analysis/`、`frontend/`、`tests/`）**
   - 联动 45 颗 NASA PCoE 实测 IGBT/MOSFET 器件与 135 条 `Turn-On / Leakage / Breakdown` V-I 曲线，严格按型号+器件类别+命名测试条件一致原则执行参数核验（缺条件或型号不在库明确返回 `unverifiable`）。
   - 配备完整 `pytest` 单元测试/接口集成测试与 Playwright 浏览器端到端验收脚本（[scripts/verify_ui.py](scripts/verify_ui.py)）。

---

## 平台界面预览

| 器件参数库与筛选 | 实测参数核验 |
|---|---|
| ![器件参数库](docs/screenshots/01_device_library.png) | ![实测参数核验](docs/screenshots/02_parameter_check.png) |

| V-I 实测波形分析 | 算法总览与诊断看板 |
|---|---|
| ![波形分析](docs/screenshots/03_waveform_analysis.png) | ![总览看板](docs/screenshots/04_overview.png) |

---

## 目录结构

```text
power-device-param-platform/
├── crawler/                 # robots 审计、抓取器、解析器、Decimal 清洗器、入库管线
├── crawler_data/            # 种子 URL、公开索引摘录 raw/*.indexed.json、导出 CSV
├── database/                # SQLite Schema、幂等 UPSERT 与历史追踪管理
├── analysis/                # 参数条件比对引擎与数据质量审计
├── backend/                 # FastAPI 应用入口与 4 个 REST 路由模块
├── frontend/                # 静态前端与 ECharts/React 交互页面
├── scripts/                 # Playwright 浏览器端到端验收脚本
├── tests/                   # 清洗、数据库、参数比对、管线、HTTP API 自动化测试
├── docs/                    # 验收报告、Stage 1 规范说明与 UI 截图
└── logs/                    # robots 审计与验收记录
```

---

## 快速启动与测试

```bash
# 1. 安装依赖
pip install -r requirements.txt

# 2. 离线重放采集与幂等入库校验
python -m crawler.pipeline --mode indexed --verify-upsert

# 3. 启动本地全栈服务（默认 http://127.0.0.1:8018/ ，API 文档 /docs）
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8018

# 4. 运行自动化测试与质量检查
python -m pytest -v
python -m analysis.data_quality
```

> 配套故障诊断与寿命预测算法主仓库见：[rf-power-fault-diagnosis](https://github.com/longgragon826-cloud/rf-power-fault-diagnosis)
