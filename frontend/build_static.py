"""Package the same ES modules with vendored UMD runtimes. No node required."""
from pathlib import Path
from shutil import copyfile

root = Path(__file__).resolve().parent
out = root / "static"
(out / "src").mkdir(exist_ok=True, parents=True)
for src in (root / "src").iterdir():
    if src.is_file() and src.name != "runtime.js":
        copyfile(src, out / "src" / src.name)
(out / "src/runtime.js").write_text(
    "export const {React, echarts, htm} = window; export const {createRoot} = window.ReactDOM;\n",
    encoding="utf8")
scripts = ""
for js in ("react.production.min.js", "react-dom.production.min.js", "htm.umd.js", "echarts.min.js"):
    if not (out / "vendor" / js).exists():
        raise FileNotFoundError(js)
    scripts += f'<script src="/vendor/{js}"></script>\n'
page = (root / "index.html").read_text(encoding="utf8")
(out / "index.html").write_text(page.replace('<script type="module"', scripts+'<script type="module"'), encoding="utf8")

