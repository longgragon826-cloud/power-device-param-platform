from unittest.mock import Mock

import pytest
import requests

from crawler.cleaner import clean_parameters
from crawler.fetcher import Fetcher, ROBOTS
from crawler.parser import parse_page
from crawler.sources.toshiba import discover, PILOTS, BASE


def response(status, body):
    r = requests.Response()
    r.status_code = status
    r._content = body.encode()
    return r


def test_denial_stops_all_requests(tmp_path):
    client = Fetcher("denied", tmp_path)
    client.session.get = Mock(return_value=response(403, "Access denied"))
    with pytest.raises(PermissionError):
        client.audit()
    with pytest.raises(PermissionError):
        client.get(PILOTS[0])
    assert client.session.get.call_count == 1


def test_rules_and_retry(tmp_path, monkeypatch):
    monkeypatch.setattr("crawler.fetcher.time.sleep", lambda delay: None)
    client = Fetcher("retry", tmp_path)
    client.session.get = Mock(side_effect=[
        response(200, "User-agent: *\nDisallow: /*400v-900v*\nCrawl-delay: 3"),
        response(429, ""), response(503, ""), response(200, "<html>ok</html>")])
    client.audit()
    assert client.delay == 3
    with pytest.raises(PermissionError):
        client.get(PILOTS[1])
    assert client.get(PILOTS[0]) == b"<html>ok</html>"
    assert client.session.get.call_count == 4
    assert (client.raw / "detail.TK20A25D.html").exists()


def test_html_entry_and_discovery():
    url = PILOTS[0]
    assert discover(f'<a href="{url}">part</a><a href="https://example.org/">x</a>', BASE) == [url]
    html = b"""<h1>TK20A25D</h1><table><tr><th>Drain-Source voltage</th>
        <td>V<sub>DSS</sub></td><td>250</td><td>V</td></tr></table>"""
    assert parse_page(html, url)[1]["vds_max"] == ("250 V", None)
    with pytest.raises(ValueError):
        parse_page(html, PILOTS[1])


def test_breakdown_and_invalid_units_are_not_ratings():
    raw = {"drain_source_breakdown_voltage": "260 V", "pd_max": "-50 W",
           "id_max": "3 kHz", "qg_typ": "1e999 nC", "rds_on_max": "1 MΩ"}
    rows = {r["param_name"]: r["value"] for r in clean_parameters(raw)}
    assert rows["rds_on_max"] == 1e6
    assert all(rows[k] is None for k in ("vds_max", "pd_max", "id_max", "qg_typ"))

