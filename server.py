# -*- coding: utf-8 -*-
"""
漫画サイト新話チェッカー (PWA + Web Push)
- 登録した漫画のURLを定期的にチェックし、新話が載ったらプッシュ通知
- soraraw.com 系 sites: Chrome impersonation (curl_cffi) で Cloudflare を回避して取得
"""
import base64
import json
import re
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

try:
    from curl_cffi import requests as crequests
except ImportError:  # フォールバック
    crequests = None

try:
    from pywebpush import webpush, WebPushException
except ImportError:
    webpush = None

BASE = Path(__file__).parent
DATA_FILE = BASE / "data.json"
KEYS_FILE = BASE / "vapid_keys.json"
CHECK_INTERVAL = 600  # 秒 (10分ごと)

app = FastAPI(title="Manga Notifier")

# ---------------------------------------------------------------- storage
_lock = threading.Lock()

def _load() -> dict:
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"follows": {}, "subs": [], "next_id": 1}

def _save(data: dict) -> None:
    DATA_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")

# ---------------------------------------------------------------- vapid keys
def _load_vapid() -> dict:
    if KEYS_FILE.exists():
        try:
            return json.loads(KEYS_FILE.read_text())
        except Exception:
            pass
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization

    key = ec.generate_private_key(ec.SECP256R1())
    priv_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    pub_raw = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    pub_b64 = base64.urlsafe_b64encode(pub_raw).rstrip(b"=").decode()
    keys = {"private_key": priv_pem, "public_key": pub_b64}
    KEYS_FILE.write_text(json.dumps(keys), encoding="utf-8")
    return keys

VAPID = _load_vapid()

# ---------------------------------------------------------------- fetching
CHAPTER_RE = re.compile(r"ch-(\d+)")
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S)
OG_RE = re.compile(r'<meta\s+property="og:title"\s+content="([^"]*)"')

def normalize_manga_url(url: str) -> str:
    """/ch-87 のような話URLから作品トップURLを求める"""
    url = url.strip()
    return re.sub(r"/ch-\d+/?$", "", url)

def fetch_latest(manga_url: str):
    """作品ページから (タイトル, 最新話数) を返す。失敗時は例外。"""
    if crequests is None:
        raise RuntimeError("curl_cffi が未インストールです")
    r = crequests.get(manga_url, impersonate="chrome", timeout=30)
    r.raise_for_status()
    html = r.content.decode("utf-8", errors="replace")
    nums = [int(n) for n in CHAPTER_RE.findall(html)]
    if not nums:
        raise RuntimeError("ページから話数を検出できませんでした (ブロックされている可能性)")
    latest = max(nums)
    m = OG_RE.search(html) or TITLE_RE.search(html)
    title = m.group(1).strip() if m else manga_url
    title = re.sub(r"\s*(raw)?\s*[｜|]\s*Soraraw\s*$", "", title).strip()
    title = re.sub(r"\s+raw$", "", title)
    return title, latest

# ---------------------------------------------------------------- push
def send_push(payload: dict) -> None:
    if webpush is None:
        print("[push] pywebpush 未インストール: 通知をスキップ", payload)
        return
    dead = []
    with _lock:
        data = _load()
        subs = list(data["subs"])
    for sub in subs:
        try:
            webpush(
                subscription_info=sub,
                data=json.dumps(payload, ensure_ascii=False),
                vapid_private_key=VAPID["private_key"],
                vapid_claims={"sub": "mailto:manga-notifier@example.com"},
                options={"TTL": 86400, "header": {"Urgency": "normal"}},
            )
        except WebPushException as e:
            resp = getattr(e, "response", None)
            if resp is not None and resp.status_code in (404, 410):
                dead.append(sub)
            else:
                print("[push] 送信失敗:", e)
        except Exception as e:
            print("[push] 送信失敗:", e)
    if dead:
        with _lock:
            data = _load()
            data["subs"] = [s for s in data["subs"] if s not in dead]
            _save(data)

# ---------------------------------------------------------------- checker
def check_one(fid: int, silent: bool = False) -> None:
    with _lock:
        data = _load()
        f = data["follows"].get(str(fid))
        if not f:
            return
        url, known = f["url"], f.get("latest")
    try:
        manga_url = normalize_manga_url(url)
        title, latest = fetch_latest(manga_url)
    except Exception as e:
        print(f"[check] id={fid} 失敗: {e}")
        with _lock:
            data = _load()
            if str(fid) in data["follows"]:
                data["follows"][str(fid)]["error"] = str(e)
                data["follows"][str(fid)]["last_checked"] = int(time.time())
                _save(data)
        return
    with _lock:
        data = _load()
        if str(fid) not in data["follows"]:
            return
        f = data["follows"][str(fid)]
        f.update(title=title, latest=latest, error=None, last_checked=int(time.time()))
        prev = f.get("known_latest")
        f["known_latest"] = latest
        _save(data)
    # 初回登録時は known_latest=None → 通知しない (ベースライン確定)
    if not silent and prev is not None and latest > prev:
        send_push({
            "title": f"新話: {title}",
            "body": f"第{latest}話が更新されました",
            "url": f"{manga_url}/ch-{latest}",
            "tag": f"manga-{fid}-{latest}",
        })

def checker_loop():
    while True:
        time.sleep(CHECK_INTERVAL)
        with _lock:
            ids = list(json.loads(DATA_FILE.read_text(encoding="utf-8"))["follows"].keys()) if DATA_FILE.exists() else []
        for fid in ids:
            check_one(fid)

@app.on_event("startup")
def _startup():
    threading.Thread(target=checker_loop, daemon=True).start()

# ---------------------------------------------------------------- API
@app.get("/api/vapid-public")
def vapid_public():
    return {"publicKey": VAPID["public_key"]}

@app.get("/api/follows")
def list_follows():
    with _lock:
        data = _load()
    out = []
    for fid, f in data["follows"].items():
        out.append({
            "id": int(fid), "url": f["url"], "title": f.get("title"),
            "latest": f.get("latest"), "error": f.get("error"),
            "last_checked": f.get("last_checked"),
            "manga_url": normalize_manga_url(f["url"]),
        })
    out.sort(key=lambda x: x["id"])
    return {"follows": out, "sub_count": len(data["subs"])}

@app.post("/api/follows")
async def add_follow(request: Request):
    body = await request.json()
    url = (body.get("url") or "").strip()
    if not url.startswith("http"):
        return JSONResponse({"error": "http:// から始まるURLを指定してください"}, status_code=400)
    with _lock:
        data = _load()
        fid = str(data["next_id"])
        data["next_id"] += 1
        data["follows"][fid] = {"url": url, "known_latest": None, "title": None, "latest": None}
        _save(data)
    threading.Thread(target=check_one, args=(int(fid),), daemon=True).start()
    return {"id": int(fid)}

@app.delete("/api/follows/{fid}")
def del_follow(fid: int):
    with _lock:
        data = _load()
        data["follows"].pop(str(fid), None)
        _save(data)
    return {"ok": True}

@app.post("/api/check/{fid}")
def force_check(fid: int):
    check_one(fid)
    return {"ok": True}

@app.get("/api/ping")
def ping():
    """外部のキープアライブ/cron用: 全作品のチェックを実行して通知する"""
    with _lock:
        ids = list(json.loads(DATA_FILE.read_text(encoding="utf-8"))["follows"].keys()) if DATA_FILE.exists() else []
    for fid in ids:
        check_one(int(fid))
    return {"ok": True, "checked": len(ids), "time": int(time.time())}

@app.post("/api/subscribe")
async def subscribe(request: Request):
    sub = await request.json()
    if not isinstance(sub, dict) or "endpoint" not in sub:
        return JSONResponse({"error": "不正なサブスクリプション"}, status_code=400)
    with _lock:
        data = _load()
        if sub not in data["subs"]:
            data["subs"].append(sub)
            _save(data)
    return {"ok": True}

@app.delete("/api/subscribe")
async def unsubscribe(request: Request):
    sub = await request.json()
    with _lock:
        data = _load()
        data["subs"] = [s for s in data["subs"] if s.get("endpoint") != sub.get("endpoint")]
        _save(data)
    return {"ok": True}

# ---------------------------------------------------------------- static
app.mount("/static", StaticFiles(directory=BASE / "static"), name="static")

@app.get("/manifest.webmanifest")
def manifest():
    return FileResponse(BASE / "static" / "manifest.webmanifest",
                        media_type="application/manifest+json")

@app.get("/sw.js")
def sw():
    return FileResponse(BASE / "static" / "sw.js",
                        media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})

@app.get("/")
def index():
    return FileResponse(BASE / "static" / "index.html")

if __name__ == "__main__":
    import os
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run(app, host="0.0.0.0", port=port)
