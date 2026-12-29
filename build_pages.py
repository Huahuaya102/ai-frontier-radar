import argparse
import datetime as dt
import json
from pathlib import Path

import editorial
import radar

ROOT = Path(__file__).resolve().parent
UPDATE_TIME = "09:17"


def build(output, update, proxy):
    radar.init()
    sources = radar.sources()
    if update:
        results = radar.sync({"proxy": proxy}, sources)
        for name, outcome in results.items():
            print(f"{name}: {outcome}")
    cutoff = (dt.datetime.now(radar.UTC) - dt.timedelta(days=180)).isoformat(timespec="seconds")
    with radar.connect() as db:
        records = {row["source"]: dict(row) for row in db.execute("SELECT * FROM status")}
        items = [dict(row) for row in db.execute("""
            SELECT * FROM items WHERE coalesce(published, first_seen) >= ?
            ORDER BY coalesce(published, first_seen) DESC, url LIMIT 5000
        """, (cutoff,))]
    editorial.attach(items, update)
    snapshot = {"items": items, "status": {
        "sources": [{**source, **records.get(source["name"], {})} for source in sources],
        "busy": False, "time": UPDATE_TIME, "timezone": "Asia/Shanghai",
    }}
    html = (ROOT / "index.html").read_text(encoding="utf-8")
    paths = ("", "search", "sources", *("topic/" + key for key in radar.TOPICS))
    for path in paths:
        directory = output / path
        directory.mkdir(parents=True, exist_ok=True)
        relative = "../" * len(path.split("/")) if path else "./"
        (directory / "index.html").write_text(
            html.replace('data-path="/" data-root="./"', f'data-path="/{path}" data-root="{relative}"'), encoding="utf-8"
        )
    (output / "radar.json").write_text(json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    (output / ".nojekyll").touch()


if __name__ == "__main__":
    import os

    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, default=ROOT / "data" / "radar.sqlite3")
    parser.add_argument("--output", type=Path, default=ROOT / "dist")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    radar.DB = args.db.resolve()
    build(args.output, not args.offline, os.getenv("RADAR_PROXY", ""))
