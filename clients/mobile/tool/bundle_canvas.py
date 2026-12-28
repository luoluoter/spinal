"""Bundle Body's existing canvas with local demo data."""

from pathlib import Path

app = Path(__file__).resolve().parents[1]
source = app.parents[1] / "spinal-cord/runtime/nerve_canvas.html"
html = source.read_text(encoding="utf-8")
startup = "try{const saved=JSON.parse(sessionStorage.getItem(cache));"
before_startup, separator, _ = html.rpartition(startup)
if not separator:
    raise SystemExit("Canvas startup changed. Update the mobile bundle adapter.")

before_startup = before_startup.replace(
    "</style>",
    "@media(max-width:720px){.toolbar{top:1rem;bottom:auto}.legend{"
    "max-width:calc(100% - 2rem)}}"
    "</style>",
    1,
)
before_startup = before_startup.replace(
    "if(item.id.startsWith('organ:') && item.kind!=='mobile-service'){",
    "if(!window.bodyMobileCanvas && item.id.startsWith('organ:') && item.kind!=='mobile-service'){",
)
demo = (app / "tool/mobile_demo.js").read_text(encoding="utf-8")
asset = app / "assets/nerve_canvas.html"
asset.parent.mkdir(exist_ok=True)
asset.write_text(before_startup + demo + "\n</script>\n</html>\n", encoding="utf-8")
