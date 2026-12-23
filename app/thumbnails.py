"""Observe the public thumbnail at collection time. No viewer data is inferred."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import logging
import time
from urllib.parse import urlparse

import requests
from PIL import Image
from . import db


def picture(raw):
    with Image.open(BytesIO(raw)) as img:
        if img.width*img.height>4000000:
            raise ValueError("Imagem grande demais")
        pixels = img.convert("RGB").resize((320,180),Image.Resampling.LANCZOS)
    content = BytesIO()
    pixels.save(content,"JPEG",quality=92)
    return sha256(pixels.tobytes()).hexdigest(), content.getvalue()


def observe(row):
    url = row["image"]
    parsed = urlparse(url)
    if parsed.scheme!="https" or parsed.netloc!="i.ytimg.com":
        return
    try:
        with requests.get(url,timeout=(3,8),stream=True,allow_redirects=False,
                          headers={"Cache-Control":"no-cache"}) as response:
            if response.status_code!=200:
                return
            raw = response.raw.read(2_000_000)
        key, jpeg = picture(raw)
    except (OSError, ValueError, requests.RequestException, Image.DecompressionBombError):
        return
    with db.connect() as conn:
        active = conn.execute("""UPDATE videos SET thumb_due=NULL
            WHERE id=%s AND NOT paused AND thumb_due=%s AND image=%s RETURNING id""",
            (row["id"],row["thumb_due"],url)).fetchone()
        if not active:
            return
        art = conn.execute("""INSERT INTO artwork(video,fingerprint,picture) VALUES (%s,%s,%s)
             ON CONFLICT(video,fingerprint) DO UPDATE SET fingerprint=excluded.fingerprint RETURNING id""",
             (row["id"],key,jpeg)).fetchone()
        conn.execute("INSERT INTO sightings VALUES (%s,clock_timestamp())",(art["id"],))


def run():
    with ThreadPoolExecutor(max_workers=4) as pool:
        while True:
            try:
                with db.connect() as conn:
                    rows = conn.execute("""UPDATE videos SET thumb_due=now()+interval '15 minutes'
                        WHERE id IN (SELECT id FROM videos WHERE thumb_due<=now() AND NOT paused
                        AND (auto_until>now() OR (auto_until IS NULL AND (pinned OR included))) AND image LIKE 'https://i.ytimg.com/%%'
                        ORDER BY thumb_due,published DESC LIMIT 24 FOR UPDATE SKIP LOCKED)
                        RETURNING id,image,thumb_due""").fetchall()
                list(pool.map(observe,rows))
                time.sleep(2 if rows else 15)
            except Exception:
                logging.exception("Erro na coleta de miniaturas")
                time.sleep(30)
