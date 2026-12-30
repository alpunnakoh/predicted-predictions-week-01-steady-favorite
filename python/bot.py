"""Bot prediction-market paper konservatif untuk predicted-predictions-week-01.

Strategi (gamma=10 menghukum varians jauh lebih keras daripada return):
beli sisi favorit kuat (ask 0.87-0.99) di market Polymarket berlikuiditas
tinggi yang berakhir dekat akhir race, posisi kecil terdiversifikasi
(cap ~0.8% equity per market, total ~9.6%, maks 12 posisi, maks 3 per tema),
lalu pegang menuju resolusi / theta sambil exit disiplin: ambil untung di
bid >= 0.995, potong bila bid jatuh 0.08 di bawah harga masuk, ratakan
semua menjelang akhir race. Ini fallback favorit-kuat yang jujur: tidak ada
klaim mispricing terverifikasi, edge yang diincar hanya bias
favorit-longshot + peluruhan waktu, dengan varians dijaga sekecil mungkin
sambil tetap melewati gate >=10 fills.

Harga dari Polymarket Gamma + CLOB publik (predicted.gg tidak mengirim
quote); equity/posisi dari predicted.gg. Setiap order race ter-tag
mf1.<commit8>.<n> dengan counter persisten. Order yang ambigu (timeout)
tidak pernah dikirim ulang: counter sudah maju dan siklus berikutnya
rekonsiliasi dari posisi live.

Env: CT_API_KEY, RACE_COMMIT8 wajib. Opsional: PREDICTED_API_URL /
CT_API_URL, POLL_INTERVAL_SEC, DRY_RUN=1, ONCE=1, BOT_STATE.
"""

import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

RACE_END = datetime(2027, 1, 2, 23, 47, tzinfo=timezone.utc).timestamp()
UA = "alpunnakoh-steady-favorite"
PER_MARKET = 0.008          # cap notional per market, fraksi equity
TOTAL_CAP = 0.096           # cap total exposure
MAX_POSISI = 12
ASK_MIN, ASK_MAX = 0.87, 0.99
SPREAD_MAX = 0.02
VOL24_MIN = 6000.0
LIKUID_MIN = 5000.0
TEMA = ("cuba", "iran", "russia", "bitcoin", "ukraine", "israel",
        "china", "taiwan", "fed", "openai", "google")
LARANG = ("o/u", " vs ", "spread:", "handicap", "exact score")


def log(pesan):
    print(f"[{datetime.now(timezone.utc).isoformat()}] {pesan}", flush=True)


def ambil_json(url, kunci=None, payload=None, coba=3):
    """GET/POST JSON dengan retry backoff; hanya untuk bacaan & harga.

    Order TIDAK lewat sini: POST order yang timeout bersifat ambigu dan
    tidak boleh di-retry membabi buta (lihat kirim_order).
    """
    terakhir = None
    for i in range(coba):
        req = urllib.request.Request(
            url,
            data=None if payload is None else json.dumps(payload).encode(),
            method="GET" if payload is None else "POST",
            headers={"Accept": "application/json", "User-Agent": UA,
                     "Accept-Encoding": "identity",
                     "Content-Type": "application/json",
                     **({"Authorization": f"Bearer {kunci}"} if kunci else {})},
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code < 500:  # 404 simbol tak dikenal: jangan retry
                raise RuntimeError(f"HTTP {exc.code} {url}") from exc
            terakhir = exc
            if i + 1 < coba:
                time.sleep(2 ** i)
        except (urllib.error.URLError, OSError, ValueError,
                http.client.HTTPException) as exc:
            terakhir = exc
            if i + 1 < coba:
                time.sleep(2 ** i)
    raise RuntimeError(f"gagal {url}: {terakhir}")


def simbol_kontrak(slug, sisi, token):
    """Nama simbol predicted.gg dari slug Polymarket (<SLUG>_<SISi>.POLYMARKET)."""
    akhiran = f"_{sisi}.POLYMARKET"
    nama = re.sub(r"[^A-Z0-9]+", "_", slug.upper()).strip("_")
    ruang = 64 - len(akhiran)
    if len(nama) > ruang:
        sidik = hashlib.sha256(f"{nama}:{token}".encode()).hexdigest()[:8].upper()
        nama = f"{nama[:ruang - 9].rstrip('_')}_{sidik}"
    return nama + akhiran


class Bot:
    def __init__(self):
        self.base = (os.environ.get("PREDICTED_API_URL", "").strip()
                     or os.environ.get("CT_API_URL", "").strip()
                     or "https://api.predicted.gg").rstrip("/")
        self.kunci = os.environ.get("CT_API_KEY", "").strip()
        self.commit8 = os.environ.get("RACE_COMMIT8", "").strip()
        if not self.kunci or not re.fullmatch(r"[0-9a-f]{8}", self.commit8):
            raise RuntimeError("CT_API_KEY dan RACE_COMMIT8 (8 hex) wajib")
        self.dry = os.environ.get("DRY_RUN") == "1"
        self.poll = int(os.environ.get("POLL_INTERVAL_SEC", "300"))
        self.state_path = os.environ.get(
            "BOT_STATE",
            os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         ".bot-state.json"))
        self.state = {"seq": 0, "masuk": {}, "puncak": 0.0, "jeda_sampai": 0}
        try:
            with open(self.state_path, encoding="utf-8") as fh:
                self.state.update(json.load(fh))
        except (OSError, ValueError):
            pass

    def simpan(self):
        tmp = self.state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.state, fh)
        os.replace(tmp, self.state_path)

    # --- predicted.gg -------------------------------------------------
    def akun_dan_posisi(self):
        akun = ambil_json(self.base + "/v1/account", self.kunci)
        equity = float(akun.get("equity") or 0)
        if equity <= 0:
            raise RuntimeError(f"equity tidak valid: {akun}")
        posisi = {}
        for item in ambil_json(self.base + "/v1/positions",
                               self.kunci).get("items", []):
            qty = float(item.get("qty") or 0)
            if qty > 0:
                posisi[str(item["symbol"])] = (qty, str(item.get("qty")))
        return equity, posisi

    def instrumen_terbuka(self, simbol_list):
        """Cek kandidat satu-satu; daftar penuh instrumen rapuh & raksasa."""
        terbuka = set()
        for simbol in simbol_list:
            try:
                i = ambil_json(self.base + "/v1/instruments/"
                               + urllib.request.quote(simbol, safe=""),
                               self.kunci)
            except RuntimeError:
                continue
            if (i.get("tradable") and not i.get("close_only")
                    and i.get("resolution_status") == "open"):
                terbuka.add(simbol)
        return terbuka

    def kirim_order(self, payload):
        """Satu kali kirim, tanpa retry. Counter maju SEBELUM kirim dan
        disimpan, jadi timeout ambigu tidak pernah jadi order ganda;
        siklus berikut rekonsiliasi dari posisi live."""
        self.state["seq"] += 1
        payload["client_order_id"] = f"mf1.{self.commit8}.{self.state['seq']}"
        self.simpan()
        if self.dry:
            log(f"DRY {payload}")
            return {"order": {"status": "dry"}}
        req = urllib.request.Request(
            self.base + "/v1/orders",
            data=json.dumps(payload).encode(), method="POST",
            headers={"Accept": "application/json", "User-Agent": UA,
                     "Content-Type": "application/json",
                     "Authorization": f"Bearer {self.kunci}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                hasil = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            log(f"order ditolak {payload['client_order_id']}: HTTP {exc.code} "
                f"{exc.read().decode('utf-8', 'replace')[:300]}")
            return None
        except (urllib.error.URLError, OSError) as exc:
            log(f"order AMBIGU {payload['client_order_id']} ({exc}); "
                "tidak dikirim ulang, rekonsiliasi siklus berikut")
            return None
        order = hasil.get("order") or {}
        log(f"{payload['side']} {payload['symbol']} "
            f"id={payload['client_order_id']} status={order.get('status')} "
            f"filled={order.get('filled_qty')}")
        return hasil

    # --- Polymarket ---------------------------------------------------
    def kandidat(self):
        """Favorit kuat likuid berakhir dekat race, dari Gamma + buku CLOB."""
        sekarang = time.time()
        mentah = []
        for offset in range(0, 2000, 100):
            halaman = ambil_json(
                "https://gamma-api.polymarket.com/markets?active=true"
                "&closed=false&order=volume24hr&ascending=false"
                f"&limit=100&offset={offset}")
            if not halaman:
                break
            mentah += halaman
        saring = []
        for m in mentah:
            try:
                akhir = datetime.fromisoformat(
                    m["endDate"].replace("Z", "+00:00")).timestamp()
                harga = [float(x) for x in json.loads(m["outcomePrices"])]
                token = json.loads(m["clobTokenIds"])
                vol = float(m.get("volume24hr") or 0)
                likuid = float(m.get("liquidity") or 0)
            except (KeyError, TypeError, ValueError):
                continue
            judul = (m.get("question") or "").lower()
            if len(harga) != 2 or len(token) != 2:
                continue
            if not (sekarang + 4 * 3600 < akhir < RACE_END + 60 * 86400):
                continue
            if vol < VOL24_MIN or likuid < LIKUID_MIN:
                continue
            if any(k in judul for k in LARANG):
                continue
            sisi = "YES" if harga[0] >= harga[1] else "NO"
            idx = 0 if sisi == "YES" else 1
            if not ASK_MIN - 0.02 <= harga[idx] <= ASK_MAX:
                continue
            saring.append({
                "symbol": simbol_kontrak(m["slug"], sisi, token[idx]),
                "token": token[idx], "akhir": akhir, "vol": vol,
                "tema": next((t for t in TEMA if t in judul), m["slug"][:24]),
                "judul": m.get("question", "")[:80],
            })
        if not saring:
            return []
        buku = {}
        for doc in ambil_json("https://clob.polymarket.com/books",
                              payload=[{"token_id": k["token"]}
                                       for k in saring]):
            bid = [float(x["price"]) for x in doc.get("bids") or []]
            ask = [float(x["price"]) for x in doc.get("asks") or []]
            if bid and ask:
                buku[doc["asset_id"]] = (max(bid), min(ask))
        hasil = []
        for k in saring:
            if k["token"] not in buku:
                continue
            k["bid"], k["ask"] = buku[k["token"]]
            if ASK_MIN <= k["ask"] <= ASK_MAX and k["ask"] - k["bid"] <= SPREAD_MAX:
                hasil.append(k)
        # Utamakan yang berakhir sebelum race selesai, lalu volume terbesar.
        hasil.sort(key=lambda k: (k["akhir"] > RACE_END, -k["vol"]))
        return hasil

    def bid_posisi(self, simbol):
        info = self.state["masuk"].get(simbol)
        if not info:
            return None
        buku = ambil_json("https://clob.polymarket.com/books",
                          payload=[{"token_id": info["token"]}])
        for doc in buku:
            bid = [float(x["price"]) for x in doc.get("bids") or []]
            if bid:
                return max(bid)
        return None

    # --- satu siklus --------------------------------------------------
    def siklus(self):
        equity, posisi = self.akun_dan_posisi()
        self.state["puncak"] = max(self.state["puncak"], equity)
        log(f"equity={equity:.2f} posisi={len(posisi)} "
            f"seq={self.state['seq']}")
        sekarang = time.time()

        # Exit dulu: ambil untung / potong / ratakan akhir race / drawdown.
        turun = equity < self.state["puncak"] * 0.985
        if turun and sekarang >= self.state["jeda_sampai"]:
            log("drawdown guard: ratakan dan jeda 12 jam")
            self.state["jeda_sampai"] = sekarang + 12 * 3600
        for simbol, (qty, qty_teks) in list(posisi.items()):
            info = self.state["masuk"].get(simbol, {})
            alasan = None
            if turun or sekarang > RACE_END - 3 * 3600:
                alasan = "ratakan"
            else:
                try:
                    bid = self.bid_posisi(simbol)
                except RuntimeError:
                    bid = None
                if bid is not None and bid >= 0.995:
                    alasan = f"ambil untung bid={bid}"
                elif (bid is not None and info.get("ask")
                      and bid <= info["ask"] - 0.08):
                    alasan = f"potong bid={bid} masuk={info['ask']}"
            if alasan:
                log(f"exit {simbol}: {alasan}")
                if self.kirim_order({
                        "symbol": simbol, "asset_class": "prediction",
                        "side": "sell", "type": "market", "qty": qty_teks,
                        "time_in_force": "gtc"}):
                    self.state["masuk"].pop(simbol, None)
                    posisi.pop(simbol, None)
        self.simpan()
        if sekarang < self.state["jeda_sampai"] or sekarang > RACE_END - 3 * 3600:
            return
        if len(posisi) >= MAX_POSISI:
            return

        # Exposure kini didekati dari harga masuk tercatat.
        exposure = sum(self.state["masuk"].get(s, {}).get("notional", 0)
                       for s in posisi)
        if exposure >= equity * TOTAL_CAP:
            return
        tema_terpakai = {}
        for s in posisi:
            t = self.state["masuk"].get(s, {}).get("tema")
            if t:
                tema_terpakai[t] = tema_terpakai.get(t, 0) + 1
        daftar = self.kandidat()
        log(f"kandidat={len(daftar)}")
        for k in daftar:
            if len(posisi) >= MAX_POSISI or exposure >= equity * TOTAL_CAP:
                break
            if k["symbol"] in posisi:
                continue
            if k["symbol"] not in self.instrumen_terbuka([k["symbol"]]):
                continue
            if tema_terpakai.get(k["tema"], 0) >= 3:
                continue
            notional = min(equity * PER_MARKET, equity * TOTAL_CAP - exposure)
            if notional < 5:
                break
            log(f"buka {k['symbol']} ask={k['ask']} bid={k['bid']} "
                f"vol24={k['vol']:.0f} tema={k['tema']} :: {k['judul']}")
            hasil = self.kirim_order({
                "symbol": k["symbol"], "asset_class": "prediction",
                "side": "buy", "type": "market",
                "notional": f"{notional:.2f}", "time_in_force": "gtc"})
            if hasil:
                self.state["masuk"][k["symbol"]] = {
                    "token": k["token"], "ask": k["ask"], "tema": k["tema"],
                    "notional": notional, "akhir": k["akhir"]}
                posisi[k["symbol"]] = (notional / k["ask"], "0")
                exposure += notional
                tema_terpakai[k["tema"]] = tema_terpakai.get(k["tema"], 0) + 1
                self.simpan()

    def jalan(self):
        while time.time() < RACE_END:
            try:
                self.siklus()
            except Exception as exc:  # API rapuh: catat, tunggu, coba lagi
                log(f"siklus gagal: {exc}")
            if os.environ.get("ONCE") == "1":
                return 0
            time.sleep(self.poll)
        log("race selesai")
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(Bot().jalan())
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(1)
