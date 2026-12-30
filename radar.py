import concurrent.futures
import datetime as dt
import json
import re
import sqlite3
import threading
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from urllib.request import ProxyHandler, Request, build_opener
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent
TOPICS = {
    "models": ("模型发布", r"大模型|通义千问|语言模型|language model|reasoning model|gpt|gemini|claude|qwen|llama|deepseek|foundation model"),
    "video": ("视频生成", r"视频生成|文生视频|图生视频|视频大模型|video generation|image.to.video|text.to.video|lightx2v|minimax.h3|wan2|ref2va|fl2va|comfyui|video diffusion"),
    "inference": ("推理部署", r"推理加速|模型量化|推理部署|sglang|vllm|flashattention|quantiz|inference serving|tensor parallel|cache.dit|inference acceleration"),
    "4dgs": ("4DGS", r"动态高斯|高斯泼溅|高斯溅射|4dgs|gaussian splatting|gaussian splats|dynamic gaussian"),
}
DB = ROOT / "data" / "radar.sqlite3"
UTC = dt.timezone.utc
SYNC_LOCK = threading.Lock()


def connect():
    DB.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB, factory=Database)
    db.row_factory = sqlite3.Row
    return db


class Database(sqlite3.Connection):
    def __exit__(self, *args):
        try:
            return super().__exit__(*args)
        finally:
            self.close()


def init():
    with connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS items (
                url TEXT PRIMARY KEY, title TEXT, summary TEXT, published TEXT,
                source TEXT, kind TEXT, topics TEXT, first_seen TEXT
            );
            CREATE TABLE IF NOT EXISTS status (
                source TEXT PRIMARY KEY, checked TEXT, success TEXT, count INTEGER, error TEXT
            );
            CREATE INDEX IF NOT EXISTS items_published ON items(published DESC);
        """)


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)


def plain(value):
    parser = PlainText()
    parser.feed(value or "")
    return " ".join(" ".join(parser.parts).split())


def date(value):
    if not value:
        return None
    try:
        try:
            parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            parsed = parsedate_to_datetime(value)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        return parsed.astimezone(UTC).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError):
        return None


def canonical(url):
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return ""
    if parsed.hostname in {"arxiv.org", "www.arxiv.org"} and parsed.path.startswith("/abs/"):
        return "https://arxiv.org" + re.sub(r"v\d+$", "", parsed.path)
    return urlunsplit(parsed._replace(fragment=""))


def parse(source, data):
    if source["type"] == "hub":
        for model in json.loads(data):
            repo = model.get("id") or model.get("modelId")
            if repo:
                yield repo, " · ".join(model.get("tags", [])[:8]), model.get("createdAt"), "https://huggingface.co/" + quote(repo)
        return
    root = ElementTree.fromstring(data)
    if root.tag.split("}")[-1] not in {"rss", "feed", "RDF"}:
        raise ValueError("来源未返回 RSS 或 Atom")
    for item in root.findall(".//{*}item") + root.findall(".//{*}entry"):
        def field(*names):
            for name in names:
                node = item.find("{*}" + name)
                if node is not None:
                    return "".join(node.itertext())
            return ""

        links = item.findall("{*}link")
        url = next((link.get("href") or link.text for link in links
                    if link.get("rel", "alternate") == "alternate" and (link.get("href") or link.text)), "")
        yield field("title"), field("summary", "description", "content"), field("published", "pubDate", "updated", "date"), url


def load_source(source, proxy):
    proxies = {"http": proxy, "https": proxy} if proxy else {}
    opener = build_opener(ProxyHandler(proxies))
    request = Request(source["url"], headers={"User-Agent": "PersonalAI-Radar/1.0", "Accept": "*/*"})
    with opener.open(request, timeout=12) as response:
        data = response.read(5_000_001)
    if len(data) > 5_000_000:
        raise ValueError("订阅响应超过 5 MB")
    result = []
    for title, summary, published, url in parse(source, data):
        title, summary = plain(title), plain(summary)
        url = canonical(urljoin(source["url"], url.strip())) if url else ""
        if not url or not title:
            continue
        topics = {key for key, (_, pattern) in TOPICS.items()
                  if re.search(pattern, f"{title} {summary}", re.I)}
        if source.get("topic"):
            topics.add(source["topic"])
        if source["type"] == "hub":
            topics.add("models")
        if source["kind"] == "中文报道":
            if source["name"] == "爱范儿" and not (topics or AI_NEWS.search(title + " " + summary[:200])):
                continue
            summary = summary[:160] + ("…" if len(summary) > 160 else "")
        result.append((url, title, summary[:4500], date(published), source["name"],
                       source["kind"], ",".join(sorted(topics))))
    return result


MEDIA = [
    {"name": "量子位", "type": "feed", "kind": "中文报道", "url": "https://www.qbitai.com/feed"},
    {"name": "爱范儿", "type": "feed", "kind": "中文报道", "url": "https://www.ifanr.com/feed"},
]
AI_NEWS = re.compile(
    r"(?<![a-z])ai(?![a-z])|人工智能|智能体|大模型|多模态|生成式|具身智能|机器学习|深度学习|"
    r"OpenAI|ChatGPT|Claude|Gemini|DeepSeek|通义千问|豆包|文生视频|图生视频|世界模型|高斯泼溅",
    re.I,
)


def sources():
    return json.loads((ROOT / "sources.json").read_text(encoding="utf-8")) + MEDIA


def sync(config, selected):
    if not SYNC_LOCK.acquire(blocking=False):
        return {}
    results = {}
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
            jobs = {pool.submit(load_source, source, config["proxy"]): source["name"] for source in selected}
            for job in concurrent.futures.as_completed(jobs):
                name = jobs[job]
                checked = dt.datetime.now(UTC).isoformat(timespec="seconds")
                with connect() as db:
                    try:
                        rows = job.result()
                    except Exception as exc:
                        message = f"请求失败（HTTP {exc.code}）" if hasattr(exc, "code") else f"采集失败（{type(exc).__name__}）"
                        db.execute("""INSERT INTO status VALUES (?, ?, NULL, 0, ?)
                            ON CONFLICT(source) DO UPDATE SET checked=excluded.checked,error=excluded.error""",
                                   (name, checked, message))
                        results[name] = message
                        continue
                    db.executemany("""INSERT INTO items VALUES (?,?,?,?,?,?,?,?)
                        ON CONFLICT(url) DO UPDATE SET title=excluded.title,summary=excluded.summary,
                        published=coalesce(excluded.published,items.published),topics=excluded.topics,
                        source=excluded.source,kind=excluded.kind""", [(*row, checked) for row in rows])
                    db.execute("INSERT OR REPLACE INTO status VALUES (?, ?, ?, ?, NULL)",
                               (name, checked, checked, len(rows)))
                    results[name] = len(rows)
        return results
    finally:
        SYNC_LOCK.release()
