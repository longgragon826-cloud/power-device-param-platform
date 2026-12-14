"""Live collection is opt-in. Offline mode imports archived official text extracts."""
import argparse
import csv
import json
import time
from contextlib import closing
from uuid import uuid4

from database.db_manager import connect, export_csv, log_crawl, upsert_device
from .cleaner import clean_parameters
from .fetcher import Fetcher, PROJECT, ROBOTS
from .parser import parse_page
from .sources.toshiba import BASE, DETAIL, PILOTS, discover

DATA = PROJECT / "crawler_data"
SEEDS = DATA / "seed_urls.csv"


def save_seeds(urls):
    with SEEDS.open("w", encoding="utf8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["url"])
        writer.writerows([url] for url in urls)


def collect(db, mode, single=None, limit=40):
    batch = mode + "-" + uuid4().hex
    client = Fetcher(batch) if mode == "live" else None
    results = []

    def process(url, action):
        started = time.monotonic()
        log = dict(url=url, batch_id=batch)
        if client:
            client.status = None
        try:
            result = action()
            if DETAIL.fullmatch(url):
                device, fields = parse_page(result, url)
                log["part_number"] = device["part_number"]
                params = clean_parameters(fields)
                with db:
                    upsert_device(db, device, params)
                results.append((device, params))
                print(device["part_number"], *[p["value"] for p in params])
            log["status"] = "success"
            return result
        except Exception as exc:
            db.rollback()
            log["status"] = "skipped" if isinstance(exc, PermissionError) and client and client.status is None else "failed"
            log["error_reason"] = f"{type(exc).__name__}: {exc}"
            print(url, log["error_reason"])
        finally:
            log_crawl(db, **log, elapsed_ms=round((time.monotonic()-started)*1000, 2),
                      http_status=client.status if client else None)

    if single and not DETAIL.fullmatch(single):
        raise ValueError("expected a Toshiba MOSFET detail URL")
    try:
        if client:
            process(ROBOTS, client.audit)
            if not client.rules:
                return results
        if single:
            urls = [single]
        elif client:
            urls = PILOTS.copy()
            queue = [BASE + ".html"]
            for page in queue:
                html = process(page, lambda: client.get(page))
                if html:
                    for link in discover(html, page):
                        target = urls if DETAIL.fullmatch(link) else queue
                        if link not in target:
                            target.append(link)
            if SEEDS.exists():
                with SEEDS.open(encoding="utf-8-sig") as f:
                    for row in csv.DictReader(f):
                        if DETAIL.fullmatch(row["url"]) and row["url"] not in urls:
                            urls.append(row["url"])
            save_seeds(urls)
        else:
            with SEEDS.open(encoding="utf-8-sig") as f:
                urls = list(dict.fromkeys(r["url"] for r in csv.DictReader(f)))
        for url in urls[:limit]:
            def read():
                match = DETAIL.fullmatch(url)
                if not match:
                    raise ValueError("invalid seed")
                if client:
                    return client.get(url)
                path = DATA / "raw" / (match[1] + ".indexed.json")
                return json.loads(path.read_text(encoding="utf8"))
            process(url, read)
    finally:
        if client:
            client.session.close()
        export_csv(db, DATA / "processed")
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["live", "indexed"], default="indexed")
    parser.add_argument("--url", help="single official detail URL")
    parser.add_argument("--limit", type=int, default=50, choices=range(1, 51), metavar="1..50")
    parser.add_argument("--verify-upsert", action="store_true")
    args = parser.parse_args()
    with closing(connect()) as db:
        rows = collect(db, args.mode, args.url, args.limit)
        if not rows:
            raise SystemExit("No devices imported. See crawl_logs.")
        if args.verify_upsert:
            def counts():
                return {t: db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                        for t in ("devices", "device_parameters", "parameter_history")}
            before = counts()
            for device, params in rows:
                upsert_device(db, device, params)
            after = counts()
            report = dict(replayed=len(rows), before=before, after=after)
            print(report)
            (PROJECT / "logs/idempotence.json").write_text(json.dumps(report, indent=2), encoding="utf8")
            export_csv(db, DATA / "processed")
            if before != after:
                raise RuntimeError("replay changed row counts")


if __name__ == "__main__":
    main()

