# 功率 MOSFET 参数库与 NASA 校验

本次交付使用东芝 AP 英文官网的公开搜索索引文本。2026-12-14 本机请求 robots.txt 收到 403 Access Denied，停止直接访问，未获得 Allow、Disallow 或 Crawl-delay 规则。logs/robots.txt 保存拒绝响应。在线目录发现、实时 HTML 结构和访问权限尚未在该站验证。请勿据此认定已获自动抓取许可。

## 数据来源与可重复性

- crawler_data/seed_urls.csv 记录两个指定型号与从公开搜索结果发现的官网详情 URL。raw/*.indexed.json 保存索引返回的选定原文行、来源、索引相对时间、提取时间及可解析的英文手册链接。原文行号和链接标签是索引格式。快照可能落后于官网。未将文本重新拼装成 HTML。
- logs/index_lookup.json 记录扩展查询的首轮窗口。9 个窗口未包含完整表，按字段重新定位后均找到。索引查询使用会话搜索工具，项目可离线重放提取结果。HTTP 状态未知时留空。crawl_logs 的 indexed 批次耗时是本地解析和入库用时。早期 robots 请求未单独计时。
- datasheet_version 使用产品页英文手册列表日期。TK100A08N1 的索引文档区未显示英文手册，链接及日期均为空。TK20A25D 另从其英文手册第 6.1 节补充 Vth 和导通电阻条件，见对应 JSON 的 datasheet_evidence。电阻有多项时优先选 10 V 栅压。数值完整率不代表测试条件完整率。
- 仅以明确的额定电压和电流作为 vds_max、id_max。带负号的这两项保留原文，标准列取幅值。阈值保留符号。禁止把最大额定电流与采集曲线的扫描电流峰值直接比较。
- 参数校验要求型号相同（忽略大小写与首尾空白）、器件类别一致、参考值有效、命名条件字段完整一致。V_BR 仅低于 V_DS(max) 才提示复核，缺少可比条件返回 unverifiable。NASA 设备 UID、型号、分组和 135 条原始曲线由 analysis.data_quality 调用原始加载器复核。

## 在项目根目录运行

```powershell
$py = 'D:\AI_Workspace\envs\rf-diag\Scripts\python.exe'
& $py -m crawler.pipeline --mode indexed --verify-upsert
& $py -X utf8 -m analysis.parameter_check
& $py -m analysis.data_quality
& $py -m pytest -v
& $py -m src.report --config config.yaml
```

单页可加 --url 和种子表内的完整 URL。每次导入会新增日志并刷新更新时间。--verify-upsert 在同批解析后重放整批 SQL。--mode live 独立发起 robots 审计，仅在可解析规则允许时请求产品页。访问拒绝后停止，跳转不跟随，最多尝试三次，间隔至少 1.25 秒。在线模式会更新数据库和审计文件。离线重放可能覆盖较新的在线数值，升级数据源前请保留当前库与审计记录。

## 可复用调用

```python
from contextlib import closing
from database.db_manager import connect
from analysis.parameter_check import evaluate_measurement

with closing(connect()) as db:
    result = evaluate_measurement(
        db, "TK20A25D",
        {"device_type": "MOSFET", "vth_measured": 3.8},
        {"vth_test_condition": "VDS = 10 V, ID = 1 mA, Ta = 25 °C"},
        simulated_demo=True,
    )
```

模拟标志只改变输出标注。Vth 输入单位 V，偏差以最近超限边界为分母。参数超限建议复核，不等于确定故障。
