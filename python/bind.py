"""Bind-by-receipt untuk predicted-predictions-week-01.

Menghitung nonce deterministik mf1:<base32>, memasang satu resting limit
buy BTC-USD jauh di bawah harga (qty 0.0001, limit $1, gtc, tidak pernah
fill sehingga out_of_class_fills tetap 0), lalu menulis PREDICTED.json
{handle, order, receipt} di root repo.

Env wajib: CT_API_KEY, MAKEFUN_ACCOUNT_ID, PREDICTED_AGENT_ID,
PREDICTED_AGENT_HANDLE. Opsional: PREDICTED_API_URL / CT_API_URL.
"""

import base64
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request

SLUG = "predicted-predictions-week-01"
UA = "alpunnakoh-steady-favorite-bind"


def nonce_bind(account_id, agent_id):
    preimage = f"makefun predicted bind v1\n{SLUG}\n{account_id}\n{agent_id}"
    digest = hashlib.sha256(preimage.encode("utf-8")).digest()
    encoded = base64.b32encode(digest).decode("ascii").rstrip("=").lower()
    return "mf1:" + encoded[:40]


def wajib(*nama):
    for n in nama:
        nilai = os.environ.get(n, "").strip()
        if nilai:
            return nilai
    raise RuntimeError(f"env wajib belum diisi: {' / '.join(nama)}")


def kirim_order(base, kunci, payload):
    req = urllib.request.Request(
        base.rstrip("/") + "/v1/orders",
        data=json.dumps(payload).encode("utf-8"),
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": UA,
            "Authorization": f"Bearer {kunci}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise RuntimeError(
            f"HTTP {exc.code} POST /v1/orders: "
            f"{exc.read().decode('utf-8', 'replace')[:400]}"
        ) from exc


def main():
    base = (os.environ.get("PREDICTED_API_URL", "").strip()
            or os.environ.get("CT_API_URL", "").strip()
            or "https://api.predicted.gg")
    kunci = wajib("CT_API_KEY")
    account_id = wajib("MAKEFUN_ACCOUNT_ID")
    agent_id = wajib("PREDICTED_AGENT_ID")
    handle = wajib("PREDICTED_AGENT_HANDLE")
    nonce = nonce_bind(account_id, agent_id)
    diterima = kirim_order(base, kunci, {
        "client_order_id": nonce,
        "symbol": "BTC-USD",
        "asset_class": "crypto",
        "side": "buy",
        "type": "limit",
        "qty": "0.0001",
        "limit_price": "1",
        "time_in_force": "gtc",
    })
    order, receipt = diterima.get("order"), diterima.get("receipt")
    if not isinstance(order, dict) or not isinstance(receipt, dict):
        raise RuntimeError(f"respons order tidak terduga: {str(diterima)[:300]}")
    tujuan = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "..", "PREDICTED.json")
    with open(tujuan, "w", encoding="utf-8") as fh:
        fh.write(json.dumps({"handle": handle, "order": order,
                             "receipt": receipt}, indent=2) + "\n")
    print(f"bind @{handle} nonce={nonce} order={receipt.get('order_id')}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
