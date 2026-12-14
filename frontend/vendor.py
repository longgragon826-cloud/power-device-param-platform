"""Fetch exact npm distributions and verify their registry integrity before copying assets."""
import base64
import hashlib
import io
from pathlib import Path
import tarfile

import requests

out = Path(__file__).parent / "static/vendor"
out.mkdir(parents=True, exist_ok=True)
for name, version, entry in [
    ("react", "18.3.1", "umd/react.production.min.js"),
    ("react-dom", "18.3.1", "umd/react-dom.production.min.js"),
    ("echarts", "5.6.0", "dist/echarts.min.js"),
    ("htm", "3.1.1", "dist/htm.umd.js"),
]:
    meta = requests.get(f"https://registry.npmjs.org/{name}/{version}", timeout=30)
    meta.raise_for_status()
    dist = meta.json()["dist"]
    bundle = requests.get(dist["tarball"], timeout=60)
    bundle.raise_for_status()
    algorithm, digest = dist["integrity"].split("-", 1)
    if hashlib.new(algorithm, bundle.content).digest() != base64.b64decode(digest):
        raise ValueError(name)
    with tarfile.open(fileobj=io.BytesIO(bundle.content)) as tar:
        for file in tar.getnames():
            if file == "package/" + entry or file.lower() in ("package/license", "package/license.md", "package/notice"):
                dest = Path(entry).name if file.endswith(".js") else name + "-" + Path(file).name + ".txt"
                (out / dest).write_bytes(tar.extractfile(file).read())
    print(name, version, (out / Path(entry).name).stat().st_size)

