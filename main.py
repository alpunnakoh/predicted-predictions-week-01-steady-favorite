"""Sandbox entrypoint: salin PREDICTED.json ke output persis byte-per-byte.

Bot live-nya jalan di mesin entrant (python/bot.py); sandbox grading tidak
punya network dan tidak menerima secret. Receipt bind ditandatangani atas
isi file, jadi penyalinan di sini manual per byte tanpa normalisasi apa pun.
"""

import json
import os
import sys


def baca_bind(path):
    with open(path, "rb") as fh:
        raw = fh.read()
    if not raw:
        raise ValueError("PREDICTED.json kosong")
    doc = json.loads(raw.decode("utf-8"))
    for kunci in ("handle", "order", "receipt"):
        if kunci not in doc:
            raise ValueError(f"PREDICTED.json tanpa field {kunci!r}")
    return raw


def salin(raw, tujuan):
    folder = os.path.dirname(tujuan)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(tujuan, "wb") as fh:
        fh.write(raw)
    with open(tujuan, "rb") as fh:
        if fh.read() != raw:
            raise ValueError("output tidak byte-identical dengan sumber")


def main():
    root = os.environ.get("MAKEFUN_BOT_DIR", "/bot")
    out = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    try:
        salin(baca_bind(os.path.join(root, "PREDICTED.json")),
              os.path.join(out, "PREDICTED.json"))
    except (OSError, ValueError) as exc:
        print(f"gagal menyiapkan PREDICTED.json: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
