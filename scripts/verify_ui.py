"""Real loopback HTTP and headless Chromium acceptance. Run from project root."""
import argparse
import hashlib
import json
from pathlib import Path
import socket
import sys
import threading
import time

import requests
import uvicorn
from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from backend.main import app

OUT = ROOT / "docs/screenshots"
BASE = "http://127.0.0.1:8018"


def verify(replay):
    report = {"http": {}, "errors": [], "screenshots": {}}
    for path in ["/api/health", "/api/devices/summary", "/api/analysis/test-records", "/"]:
        response = requests.get(BASE + path, timeout=10)
        report["http"][path] = response.status_code
        assert response.status_code == 200
    print(report["http"], flush=True)
    OUT.mkdir(exist_ok=True, parents=True)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        report["browser"] = browser.version
        page = browser.new_page(viewport={"width": 1536, "height": 980}, locale="zh-CN")
        page.set_default_timeout(7000)
        errors = report["errors"]
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("response", lambda r: errors.append(r.url) if r.status >= 400 else None)
        page.on("request", lambda r: errors.append(r.url) if not r.url.startswith((BASE, "data:")) else None)

        def capture(name, full=False):
            page.wait_for_timeout(350)
            target = OUT / (name + ".png")
            page.screenshot(path=str(target), full_page=full)
            with Image.open(target) as im:
                im.verify()
            with Image.open(target) as im:
                assert im.width == 1536 and im.height >= 980 and im.convert("L").getextrema()[1] > 220
                report["screenshots"][target.name] = dict(size=im.size, bytes=target.stat().st_size,
                    sha256=hashlib.sha256(target.read_bytes()).hexdigest())
        try:
            page.goto(BASE + "/?tab=library")
            page.wait_for_selector(".catalog tbody tr")
            if replay:
                with page.expect_response("**/api/crawler/run", timeout=30000) as run:
                    page.get_by_text("重放参数库").click()
                report["run"] = run.value.json()
                assert report["run"]["success"] == 39
                page.wait_for_selector(".toast")
                page.locator(".toast button").click()
            page.wait_for_selector('[data-chart="scatter"] canvas')
            assert page.locator(".kpi").count() == 4
            capture("01_device_library", True)
            search = page.get_by_label("搜索器件")
            search.fill("TK20A25D")
            assert page.locator(".catalog tbody tr").count() == 1
            page.locator(".detail").first.click()
            page.wait_for_selector('[role="dialog"] tbody tr')
            assert page.locator('[role="dialog"] tbody tr').count() == 8
            page.get_by_label("关闭").click()
            search.fill("")
            page.get_by_label("封装筛选").select_option("TO-247")
            assert set(page.locator(".package").all_text_contents()) == {"TO-247"}
            page.get_by_label("封装筛选").select_option("")
            page.locator(".soft").click()
            page.wait_for_selector(".verdict.warning")
            report["demo"] = page.locator(".verdict").inner_text()
            assert "0.30 V" in report["demo"] and "8.57%" in report["demo"]
            page.locator(".audit summary").click()
            page.evaluate("window.scrollTo(0,document.getElementById('comparison').offsetTop-88)")
            capture("02_parameter_check")
            page.locator(".form input").first.fill("2.5")
            page.wait_for_selector(".verdict.checked")
            page.locator(".conditions input").first.fill("ID = 1 mA")
            page.wait_for_selector(".verdict.unverifiable")
            assert "403" in page.locator(".logs tbody").inner_text()
            page.get_by_role("button", name="波形分析").click()
            page.wait_for_selector(".curves canvas")
            assert page.locator(".device-select option").count() == 45
            page.locator(".device-select").select_option("new_igbt_11")
            page.wait_for_selector(".curves canvas")
            assert page.locator(".curves canvas").count() == 3
            assert "model_not_in_database" in page.locator(".verdict").inner_text()
            capture("03_waveform_analysis")
            page.get_by_role("button", name="数据总览").click()
            page.wait_for_selector('[data-chart="cv"] canvas')
            capture("04_overview")
            page.get_by_role("button", name="故障诊断").click()
            page.wait_for_selector(".records tbody tr")
            assert page.locator(".records tbody tr").count() == 45
            capture("05_diagnosis")
            page.locator(".records button").first.click()
            page.wait_for_selector(".curves canvas")
            assert not errors, errors
        finally:
            if errors:
                print(errors, flush=True)
            browser.close()
    report["summary"] = requests.get(BASE + "/api/devices/summary", timeout=10).json()
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--replay", action="store_true", help="append one real indexed import batch")
    args = parser.parse_args()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8018, log_level="warning"))
    thread = threading.Thread(target=server.run)
    thread.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(.1)
        assert server.started, "Port 8018 unavailable"
        report = verify(args.replay)
    finally:
        server.should_exit = True
        thread.join(15)
        assert not thread.is_alive()
    with socket.socket() as sock:
        sock.settimeout(1)
        assert sock.connect_ex(("127.0.0.1", 8018)) != 0
    report["port_released"] = True
    print(json.dumps(report, ensure_ascii=False, indent=2))
    (ROOT / "logs/ui_acceptance.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")

