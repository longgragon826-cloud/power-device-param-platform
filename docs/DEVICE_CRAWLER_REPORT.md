# 器件参数采集与可视化平台验收报告

验收日期为 2026-12-14。Stage 2 的数据库重放、接口、静态前端和浏览器交互通过本地验证。东芝实时网页采集仍受访问限制，未作在线成功声明。

## 1. 验收环境与复现

Windows，Python 3.11.18，FastAPI 0.168.0，Uvicorn 0.56.0，pytest 9.2.0，Playwright 1.66.0，Chrome 157.0.8103.51。指定虚拟环境的 pip check 通过。

在仓库根目录执行以下命令，打开 [本地平台](http://127.0.0.1:8018/) 或 [交互式接口文档](http://127.0.0.1:8018/docs)。

```powershell
$py = 'D:\AI_Workspace\envs\rf-diag\Scripts\python.exe'
& $py -m uvicorn backend.main:app --host 127.0.0.1 --port 8018
```

用 Ctrl+C 关闭后执行下列验收命令。浏览器脚本自行启动并关闭 Uvicorn，需要系统 Chrome、空闲端口 8018 和原 NASA 数据目录联接。

```powershell
& $py -m pytest -v
& $py -m analysis.data_quality
& $py scripts/verify_ui.py
& $py -m src.report --config config.yaml
```

## 2. 采集、清洗与数据质量

[原始 robots 响应](../logs/robots.txt) 与 [审计 JSON](../logs/robots_audit.json) 记录了 2026-12-14 01:58:28 UTC 的 HTTP 403。Allow、Disallow、Crawl-delay 未知。没有继续直接请求产品页。Stage 2 沿用已审计的[官网索引摘录](../crawler_data/raw/)及[种子 URL](../crawler_data/seed_urls.csv)，未再次向受限网站发起在线采集。

八项数值均有 39 条有效记录，按 V、A、W、V、V、Ω、pF、nC 存储。312 条均已与索引摘录重解析结果核对，完整率 100%，缺失率 0%，逻辑校验通过率 100%，阈值倒置 0 条。未作均值填补。仅 80 条参数有非空测试条件，含 39 项导通电阻、39 项栅极电荷及 TK20A25D 的两个阈值边界。手册链接与文档日期各 38 个，TK100A08N1 缺失。文档日期使用官网文档列表的时间。

[清洗器](../crawler/cleaner.py) 以 Decimal 解析并完成单位换算，最后转换为 SQLite REAL。TK100L60W 的 18 mΩ 规整为 0.018 Ω，TK6Q60W 的 820 mΩ 规整为 0.82 Ω。宽表和长表均未再出现原先两处尾差。数值变更判定忽略相对误差不超过 1e-15 的舍入差；单位变化仍记入历史。

| 正式库表 | 行数 | 验证 |
|---|---:|---|
| devices | 39 | 制造商与型号联合唯一 |
| device_parameters | 312 | 设备与参数名联合唯一 |
| parameter_history | 0 | 重放未产生虚假历史 |
| crawl_logs | 118 | 3 批各 39 条索引成功，1 条历史 HTTP 403 |
| test_records | 45 | 设备 UID 唯一，未写入模拟案例 |

命令行执行 `-m crawler.pipeline --mode indexed --verify-upsert`，两次 UPSERT 前后器件、参数、历史行数均为 39、312、0。随后由 Chrome 实际点击重放，返回成功 39、失败 0。累计日志成功率为 117 / 118 = 99.15%，只代表所有采集与导入日志中的成功比例。离线行的 HTTP 状态为空。每次重放会更新最近采集时间并追加日志，因此后续运行时总数与成功率会改变。

证据见[重放输出](../logs/stage2_replay.txt)、[浏览器重放记录](../logs/ui_replay_acceptance.json)、[质量报告](../logs/stage2_quality.txt)。四个 CSV 分别为[器件宽表](../crawler_data/processed/devices_cleaned.csv)、[参数长表](../crawler_data/processed/device_parameters.csv)、[NASA 校验明细](../crawler_data/processed/nasa_parameter_check.csv)和[采集日志](../crawler_data/processed/crawl_logs.csv)。

## 3. API 与运行边界

[应用入口](../backend/main.py) 加载四个路由模块并提供首页，CORS 允许本机 5173、4173 和 8018。更新接口采用单进程互斥锁，运行中重复提交返回 409。按本报告使用单个 Uvicorn 工作进程。本地版未配置外网访问认证。

| 方法 | 路径 | 响应或参数 |
|---|---|---|
| GET | /api/health | 状态和版本 |
| GET | /api/devices/summary | 计数、有效字段比例、日志统计及审计 |
| GET | /api/devices | keyword、package、vds_min、vds_max、sort_by、order、page、page_size |
| GET | /api/devices/{part_number} | device、parameters、history |
| GET | /api/crawler/logs | 日志与 robots 审计，支持 limit 和 offset |
| POST | /api/crawler/run | 无请求体或 indexed 默认离线重放，live 先审计 robots |
| GET | /api/analysis/overview | 只读返回 metrics.json 中 task1 至 task4 |
| GET | /api/analysis/test-records | 实测记录、状态计数与原因分布 |
| GET | /api/analysis/test-records/{device_uid}/curves | 三组 [V,A] 数据、测试条件、特征与校验结果 |
| POST | /api/analysis/parameter-check | 型号、实测值、条件与演示标记 |
| GET | /api/export/devices.csv | 器件宽表 |
| GET | /api/export/parameters.csv | 参数长表 |
| GET | /api/export/nasa-check.csv | NASA 校验 |
| GET | /api/export/crawl-logs.csv | 导入和采集日志 |

在线模式只由显式请求 `{"mode":"live"}` 启动。先检查 robots，访问被拒时终止并记录失败。测试只模拟 HTTP 传输层的 403，实际调用审计、日志和导出代码，断言只发起一次 robots 请求。实时目录发现与官网 HTML 解析尚无在线成功验证。离线重放会覆盖同型号较新的参数，切换来源前应保留数据库及审计备份。

## 4. 校验逻辑与现有实验

精确型号匹配仅忽略首尾空白和大小写。制造商歧义、器件类型不符、参考无效或条件不可比时不强行判定。当前条件按命名字段逐字匹配。V_BR 仅在低于可比的 VDS(max) 时提示欠压击穿。当前库的额定电压没有可比的击穿测试条件，正式数据的这一项无法直接校验。240、250、275 V 三个边界分支使用隔离测试库的条件验证，没有修改正式参数。

下列请求可在 /docs 中直接测试。

```json
{
  "part_number": "TK20A25D",
  "measured_params": {"device_type": "MOSFET", "vth_measured": 3.8},
  "test_conditions": {"vth_test_condition": "VDS = 10 V, ID = 1 mA, Ta = 25 °C"},
  "simulated_demo": true
}
```

模拟返回 warning。官方区间 1.5–3.5 V，超出上限 0.30 V，相对上限偏差 8.57%。条件来自[官方英文手册第 6.1 节](https://toshiba.semicon-storage.com/info/docget.jsp?did=6798&prodName=TK20A25D)。模拟标记不改变判断逻辑，缺少条件仍返回 unverifiable。**参数超限建议复核，不等于确定故障。**

NASA 数据包含 20 个 IRG4BC30K、20 个 IRF520Npbf 和 5 个 F520。通过原加载器验证 135 条 V-I 曲线，每条 200 点。配置的阈值测试电流为 0.00025 A。精确对应型号为 0，45 条均为 unverifiable，原因均为 model_not_in_database。表格与波形页面显示原始测量和原因，不将老化标签转换为故障判定。

平台只读展示 Tasks 1–4。此次读取的 AI4I 二分类 PR-AUC 为 0.8041，NASA 同族 MOSFET 显著差异特征 14 项，NPC 跨负载 Macro-F1 为 0.8186，NASA 零先验同族 ROC-AUC 为 1.0000。模型指标反映既有实验数据集上的表现。

## 5. 前端与浏览器验证

本机未发现可用的系统 Node.js/npm，交付 [Vite 工程](../frontend/package.json)和[静态入口](../frontend/static/index.html)。两者共用 [React 组件](../frontend/src/)。离线版通过 htm 绑定 React.createElement，使用 React 18.3.1、ECharts 5.6.0 和 htm 3.1.1 的本地资源。vendor.py 校验 npm 包完整性并保留许可证，运行页面无需 CDN、Babel 或 Node。

编辑源码后执行 `& $py frontend/build_static.py`。带 Node 的环境可进入 frontend 运行 npm install 和 npm run build。FastAPI 在启动时优先托管 dist，其次为 static。本次实际验收为 static 版本，未执行 npm 构建。

[端到端脚本](../scripts/verify_ui.py) 启动 127.0.0.1:8018，实测 /、/api/health、/api/devices/summary、/api/analysis/test-records 四项均返回 200。Chrome 验证了型号搜索、封装过滤、详情、模拟超限、正常输入、条件不完整、日志展开、NASA 器件切换、波形和四个页签。首次使用 --replay 实际提交离线任务，后续截图复验未追加日志。未检测到页面异常、控制台错误、失败 HTTP 响应或外部资源请求。退出时浏览器和 Uvicorn 均关闭，端口已释放。

| 截图 | PNG 尺寸 | 字节数 |
|---|---:|---:|
| [器件参数库](screenshots/01_device_library.png) | 1536 × 1406 | 156827 |
| [参数校验与审计](screenshots/02_parameter_check.png) | 1536 × 980 | 113356 |
| [NASA 波形](screenshots/03_waveform_analysis.png) | 1536 × 980 | 104104 |
| [数据总览](screenshots/04_overview.png) | 1536 × 980 | 104416 |
| [故障诊断](screenshots/05_diagnosis.png) | 1536 × 980 | 117074 |

五张图片均通过 Pillow PNG 校验。[最终浏览器记录](../logs/ui_acceptance.json)含尺寸、字节数、SHA-256、HTTP 状态和端口释放结果。

## 6. 测试结论

| 测试范围 | 通过数 |
|---|---:|
| API、静态资源、导出、真实曲线与隔离重放 | 7 |
| 清洗与单位精度 | 5 |
| 数据库和历史记录 | 6 |
| 参数校验与关联 | 5 |
| 爬虫、权限、重试及解析 | 4 |
| 合计 | 27 |

[pytest 日志](../logs/stage2_pytest.txt)记录 27 passed，0 failed，15.28 秒。Starlette 对当前 TestClient 使用 httpx 发出一条弃用警告。接口测试覆盖每个 NASA 器件对应的三条 200 点曲线。测试写入临时库及临时目录。

[原报告核验](../logs/stage2_report.txt)退出码 0，25 项交付物齐全。Stage 2 [启动前](../logs/stage2_before.json)和[结束后](../logs/stage2_after.json)对 config.yaml、src 和 results 中的 42 个文件做 SHA-256 比较，差异为 0，排除 Python 字节码缓存。此结论以 Stage 2 开始时的共享工作区为基准。

