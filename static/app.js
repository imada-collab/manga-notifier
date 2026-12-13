/* 漫画新話通知 PWA フロントエンド */
const $ = (s) => document.querySelector(s);
const isIOS = /iPad|iPhone|iPod/.test(navigator.userAgent) ||
  (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
if (isIOS) $("#iosHint").style.display = "block";

// ---------------- 一覧表示 ----------------
async function refresh() {
  try {
    const r = await fetch("/api/follows");
    const { follows, sub_count } = await r.json();
    $("#subCount").textContent = `通知端末: ${sub_count}`;
    const list = $("#list");
    if (!follows.length) {
      list.innerHTML = '<div class="empty">まだ作品が登録されていません</div>';
      return;
    }
    list.innerHTML = "";
    for (const f of follows) {
      const el = document.createElement("div");
      el.className = "item";
      const checked = f.last_checked ? new Date(f.last_checked * 1000).toLocaleString("ja-JP") : "—";
      el.innerHTML = `
        <div class="info">
          <div class="title"></div>
          <div class="meta"></div>
        </div>
        <button class="secondary check" title="今すぐチェック">更新</button>
        <button class="danger del">削除</button>`;
      el.querySelector(".title").textContent = f.title || f.url;
      const meta = el.querySelector(".meta");
      if (f.error) {
        meta.innerHTML = '<span class="err"></span> ｜ 最終確認: ' + checked;
        meta.querySelector(".err").textContent = "⚠ " + f.error;
      } else {
        meta.innerHTML =
          `最新: <span class="badge"></span> ｜ 最終確認: ${checked} ｜ ` +
          `<a href="#" class="open">開く</a>`;
        meta.querySelector(".badge").textContent = f.latest ? `${f.latest}話` : "取得中…";
        meta.querySelector(".open").addEventListener("click", (e) => {
          e.preventDefault();
          window.open(f.manga_url, "_blank");
        });
      }
      el.querySelector(".check").addEventListener("click", async () => {
        await fetch(`/api/check/${f.id}`, { method: "POST" });
        refresh();
      });
      el.querySelector(".del").addEventListener("click", async () => {
        await fetch(`/api/follows/${f.id}`, { method: "DELETE" });
        refresh();
      });
      list.appendChild(el);
    }
  } catch (e) {
    $("#list").innerHTML = '<div class="empty">サーバーに接続できません</div>';
  }
}

// ---------------- 登録 ----------------
$("#addForm").addEventListener("submit", async (e) => {
  e.preventDefault();
  const url = $("#urlInput").value.trim();
  if (!url) return;
  $("#urlInput").disabled = true;
  try {
    const r = await fetch("/api/follows", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({}));
      alert(err.error || "登録に失敗しました");
      return;
    }
    $("#urlInput").value = "";
    refresh();
  } finally {
    $("#urlInput").disabled = false;
  }
});

// ---------------- プッシュ通知 ----------------
function urlBase64ToUint8Array(base64String) {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(base64);
  return Uint8Array.from([...raw].map((c) => c.charCodeAt(0)));
}

function setPushStatus(text, cls) {
  $("#pushBtn").textContent = text;
  $("#pushBtn").className = cls ? "secondary" : "";
}

async function enablePush() {
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
    alert("このブラウザはプッシュ通知に対応していません");
    return;
  }
  const perm = await Notification.requestPermission();
  if (perm !== "granted") {
    setPushStatus("通知が拒否されました");
    return;
  }
  const reg = await navigator.serviceWorker.register("/sw.js");
  await navigator.serviceWorker.ready;
  const { publicKey } = await (await fetch("/api/vapid-public")).json();
  let sub = await reg.pushManager.getSubscription();
  if (!sub) {
    sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(publicKey),
    });
  }
  await fetch("/api/subscribe", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(sub.toJSON()),
  });
  setPushStatus("🔔 通知オン", "");
  refresh();
}

(async function initPush() {
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) {
    setPushStatus("通知非対応");
    $("#pushBtn").disabled = true;
    return;
  }
  const reg = await navigator.serviceWorker.getRegistration();
  if (reg) {
    const sub = await reg.pushManager.getSubscription();
    if (sub) setPushStatus("🔔 通知オン", "");
  }
  $("#pushBtn").addEventListener("click", enablePush);
})();

refresh();
setInterval(refresh, 30000);
