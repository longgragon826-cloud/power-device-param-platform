"""Single-origin HTTP client. Never follow redirects or retry a denial."""
import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests
from protego import Protego

from .sources.toshiba import ROOT

PROJECT = Path(__file__).resolve().parents[1]
UA = "PowerDeviceResearch/1.0"
ROBOTS = ROOT + "/robots.txt"


class Fetcher:
    def __init__(self, batch_id, project=PROJECT):
        self.batch_id = batch_id
        self.logs = project / "logs"
        self.raw = project / "crawler_data/raw" / batch_id
        for path in (self.logs, self.raw):
            path.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.session.headers["User-Agent"] = UA
        self.delay = 1.25
        self.next_time = 0
        self.rules = None
        self.blocked = False
        self.status = None

    def _request(self, url):
        for attempt in range(3):
            time.sleep(max(0, self.next_time - time.monotonic()))
            start = time.monotonic()
            self.status = None
            reason = None
            try:
                response = self.session.get(url, timeout=(6, 20), allow_redirects=False)
                self.status = response.status_code
                if self.status in (401, 403) or re.search(
                    rb"<title[^>]*>[^<]*(access denied|captcha|just a moment|verify you are human)",
                    response.content, re.I
                ):
                    self.blocked = True
                    raise PermissionError(f"access denied/challenge HTTP {self.status}")
                if self.status == 200:
                    return response
                reason = f"HTTP {self.status}"
                if self.status != 429 and not 500 <= self.status < 600:
                    raise requests.HTTPError(reason)
                wait = response.headers.get("Retry-After", "0")
                if not wait.isdigit() or int(wait) > 90:
                    self.blocked = True
                    raise PermissionError("server requested extended backoff")
                self.next_time = time.monotonic() + int(wait)
            except (requests.Timeout, requests.ConnectionError) as exc:
                reason = str(exc)
            except (PermissionError, requests.RequestException) as exc:
                reason = str(exc)
                raise
            finally:
                self.next_time = max(self.next_time, time.monotonic() + self.delay)
                record = dict(batch_id=self.batch_id, url=url, http_status=self.status,
                              attempt=attempt + 1, reason=reason,
                              elapsed_ms=round((time.monotonic() - start) * 1000, 2),
                              time=datetime.now(timezone.utc).isoformat())
                with (self.logs / "requests.jsonl").open("a", encoding="utf8") as f:
                    print(json.dumps(record), file=f)
            self.next_time = max(self.next_time, time.monotonic() + 2 ** (attempt + 1))
        self.blocked = self.status == 429
        raise requests.RequestException(reason)

    def audit(self):
        audit = dict(url=ROBOTS, user_agent=UA, permitted=False, allow=None,
                     disallow=None, crawl_delay=None)
        self.rules = None
        try:
            if self.blocked:
                raise PermissionError("session blocked")
            response = self._request(ROBOTS)
            body = response.content.decode("utf-8-sig")
            (self.raw / "robots.txt").write_bytes(response.content)
            if "<html" in body.lower() or not re.search(r"(?im)^\s*user-agent\s*:", body):
                raise PermissionError("unrecognized robots content")
            rules = Protego.parse(body)
            self.delay = max(self.delay, float(rules.crawl_delay(UA) or 0))
            for name in ("allow", "disallow", "crawl-delay", "user-agent"):
                audit[name.replace("-", "_") + "_rules"] = re.findall(
                    rf"(?im)^[ \t]*{name}:[ \t]*([^\r\n#]*)", body)
            audit.update(allow=audit.pop("allow_rules"), disallow=audit.pop("disallow_rules"),
                         crawl_delay=rules.crawl_delay(UA), permitted=True,
                         reason="Rules available. Check each URL separately.")
            self.rules = rules
        except Exception as exc:
            audit["reason"] = str(exc)
            raise
        finally:
            audit.update(http_status=self.status, checked_at=datetime.now(timezone.utc).isoformat())
            (self.logs / "robots_audit.json").write_text(json.dumps(audit, indent=2), encoding="utf8")

    def get(self, url):
        self.status = None
        if (self.blocked or not self.rules or not url.startswith(ROOT + "/")
                or not self.rules.can_fetch(url, UA)):
            raise PermissionError("session blocked, rules unavailable or URL not permitted")
        data = self._request(url).content
        (self.raw / Path(urlsplit(url).path).name).write_bytes(data)
        return data

