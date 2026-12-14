import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

ROOT = "https://toshiba.semicon-storage.com"
BASE = ROOT + "/ap-en/semiconductor/product/mosfets"
DETAIL = re.compile(re.escape(BASE) + r"/(?:12v-300v|400v-900v)-mosfets/detail\.([A-Za-z0-9_-]+)\.html")
PILOTS = [BASE + "/12v-300v-mosfets/detail.TK20A25D.html",
          BASE + "/400v-900v-mosfets/detail.TK080N60Z1.html"]
LABELS = {
    "drain-source voltage": "vds_max",
    "drain current": "id_max",
    "power dissipation": "pd_max",
    "gate threshold voltage (min)": "vth_min",
    "gate threshold voltage (max)": "vth_max",
    "drain-source on-resistance (max)": "rds_on_max",
    "input capacitance (typ.)": "ciss_typ",
    "total gate charge (typ.)": "qg_typ",
}


def discover(html, url):
    soup = BeautifulSoup(html, "lxml")
    links = (urljoin(url, a["href"]).split("#")[0] for a in soup.select("a[href]"))
    return list(dict.fromkeys(u for u in links if DETAIL.fullmatch(u) or
                              u in (BASE + "/12v-300v-mosfets.html", BASE + "/400v-900v-mosfets.html")))


def parse(content, url):
    match = DETAIL.fullmatch(url)
    if not match:
        raise ValueError("unsupported Toshiba MOSFET URL")
    part = match[1]
    sheet = version = package = None
    if isinstance(content, dict):
        if content["source_url"] != url:
            raise ValueError("snapshot URL mismatch")
        title = content["title"]
        lines = [re.sub(r"^L\d+: ", "", line) for line in content["rows"]]
        rows = [re.split(r"\s+\|\s+", line) for line in lines]
        document = "\n".join(lines).partition("Data sheet/English")[2]
        sheet = content.get("datasheet_url")
    else:
        soup = BeautifulSoup(content, "lxml", from_encoding="utf-8")
        title = " ".join(t.get_text(strip=True) for t in soup.select("title,h1"))
        rows = [[c.get_text("", strip=True) for c in tr.select("th,td")] for tr in soup.select("tr")]
        document = ""
        for a in soup.select("a[href]"):
            if "data sheet/english" in a.get_text(" ", strip=True).lower():
                sheet = urljoin(url, a["href"])
                document = a.find_parent(["tr", "li", "div"]).get_text(" ", strip=True)
                break
    if not re.search(r"(?<![\w-])" + re.escape(part) + r"(?![\w-])", title):
        raise ValueError("model/title mismatch")
    date = re.search(r"\b[A-Z][a-z]{2},\s*\d{4}", document)
    if date:
        version = date[0]
    raw = {}
    for row in rows:
        if len(row) < 2:
            continue
        label = " ".join(row[0].lower().split())
        if label == "toshiba package name":
            package = re.sub(r"【\d+†|】", "", row[1])
        name = LABELS.get(label)
        if name and len(row) in (4, 5):
            condition = row[2] if len(row) == 5 else None
            if name not in raw or (name == "rds_on_max" and "=10V" in (condition or "")):
                raw[name] = (f"{row[-2]} {row[-1]}", condition)
    if not raw:
        raise ValueError("no recognized ratings")
    if isinstance(content, dict) and content.get("datasheet_evidence"):
        evidence = content["datasheet_evidence"]
        header, threshold, resistance = [s.split(": ", 1)[1] for s in evidence["lines"]]
        ambient = re.search(r"Ta = \d+", header)[0] + " " + evidence["temperature_unit"]
        for key, condition in (("vth_min", threshold), ("vth_max", threshold),
                               ("rds_on_max", resistance)):
            raw[key] = (raw[key][0], f"{condition}, {ambient}")
    return dict(manufacturer="Toshiba", part_number=part, device_type="MOSFET", package=package,
                datasheet_url=sheet, datasheet_version=version, source_url=url), raw

