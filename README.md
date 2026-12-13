# 漫画 新話通知 (PWA + Web Push)

漫画サイト（soraraw.com 系）のURLを登録すると、新しい話が載ったか
10分ごとに自動チェックし、更新があればプッシュ通知するWebアプリです。
Android・iPad どちらのブラウザでも使えます。

## 仕組み

```
[ブラウザ (PWA)] --URL登録/購読--> [FastAPIサーバー] --10分ごと--> [対象サイト]
                                        |
                                   新話を検出
                                        v
                              Web Push (VAPID) で通知
```

- `server.py` … サーバー本体（FastAPI + curl_cffi + pywebpush）
- `static/` … PWA本体（index.html / app.js / sw.js / manifest / アイコン）
- `data.json` … 登録作品と通知購読の保存先（自動生成）
- `vapid_keys.json` … 通知用の暗号鍵（自動生成・削除しないこと）

## ローカルでの実行

```
pip install curl_cffi fastapi "uvicorn[standard]" pywebpush cryptography
python manga-notifier/server.py
# → http://127.0.0.1:8000 を開く
```

1. 右上「通知を有効化」→ 許可 → 通知ON
2. 漫画のURL（作品トップでも1話のURLでも可）を貼り付けて「登録」
3. 「更新」ボタンで今すぐチェックも可能

## スマホでの使い方

- **Android**: ChromeでサーバーのURLを開き、「通知を有効化」。
  「ホーム画面に追加」でアプリのように使えます。
- **iPad / iPhone**: **iOS 16.4以上**が必要です。Safariで開き
  共有ボタン →「ホーム画面に追加」→ 追加したアプリから開いて
  「通知を有効化」を押します（追加しない場合は通知がきません）。

## 公開サーバーでの運用（重要）

Web Push（ブラウザ通知）には **HTTPS が必要**です（localhostのみ例外）。
VPS や Render / Fly.io などに HTTPS 付きでデプロイし、そのURLに
スマホからアクセスして使ってください。

## 注意事項

- 対象サイトは Cloudflare 保護のため、通常の `requests` や `curl` では
  接続が拒否されます。このアプリは `curl_cffi`（Chromeのfingerprintsを
  真似るライブラリ）で取得しています。サイト側が対策を強化すると
  取得できなくなる可能性があります。
- サイトの案内にある通り、ドメインが変わることがあります
  （公式X: @soraraw01）。その場合は登録URLを作り直してください。
- 転載サイトのため、利用は自己責任でお願いします。
  通知は「新話があるか」の確認のみで、画像の保存・転送は行いません。

## API

| メソッド | パス | 説明 |
|---|---|---|
| GET | `/api/follows` | 登録一覧 |
| POST | `/api/follows` | 追加 `{\"url\": \"...\"}` |
| DELETE | `/api/follows/{id}` | 削除 |
| POST | `/api/check/{id}` | 今すぐチェック |
| POST | `/api/subscribe` | プッシュ購読の登録 |
| GET | `/api/vapid-public` | 通知用の公開鍵 |
