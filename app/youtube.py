"""Public YouTube Data API v3 client. Never fetch a user-supplied URL."""
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, unquote, urlsplit

import requests

KEY_FILE = Path(os.getenv("KEY_FILE", "/config/youtube.key"))
RECENT = min(50, max(1, int(os.getenv("RECENT_VIDEOS", "12"))))


class Problem(Exception):
    pass


def key_id(key):
    return hashlib.sha256(key.encode()).hexdigest()


def stored_keys():
    try:
        raw = KEY_FILE.read_text().strip()
    except FileNotFoundError:
        return []
    if raw.startswith("["):
        return json.loads(raw)
    # An existing environment override must keep the old file key dormant.
    return [{"key": raw, "note": "", "legacy": True}] if raw else []


def keys():
    env = os.getenv("YOUTUBE_API_KEY", "").strip()
    entries = [{"key": env, "note": ".env", "managed": True}] if env else []
    entries.extend(item for item in stored_keys()
                   if not env or (not item.get("legacy") and item["key"] != env))
    return entries


def get_key():
    entries = keys()
    return entries[0]["key"] if entries else ""


def write_keys(entries):
    KEY_FILE.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(dir=KEY_FILE.parent, mode="w", delete=False) as f:
        json.dump(entries, f)
    os.replace(f.name, KEY_FILE)


def lock_keys(conn):
    # Serialize file edits and request selection across web and worker processes.
    return conn.execute("SELECT last_id FROM youtube_rotation WHERE singleton FOR UPDATE").fetchone()["last_id"]


def save_key(key, note=""):
    from . import db
    if not re.fullmatch(r"[a-zA-Z0-9_-]{20,160}", key):
        raise Problem("Confira o formato da chave da API.")
    if not isinstance(note, str) or len(note) > 160 or key in note:
        raise Problem("Confira a observação.")
    if any(item["key"] in note for item in keys()):
        raise Problem("Confira a observação.")
    if any(item["key"] == key for item in keys()):
        raise Problem("Esta chave já está cadastrada.")
    api("channels", "id", key=key, id="UC_x5XG1OV2P6uZZ5FSM9Ttw")
    with db.connect() as conn:
        lock_keys(conn)
        entries = stored_keys()
        if any(item["key"] == key for item in entries):
            raise Problem("Esta chave já está cadastrada.")
        entries.append({"key": key, "note": note.strip()})
        write_keys(entries)


def remove_key(identifier):
    from . import db
    with db.connect() as conn:
        lock_keys(conn)
        if not any(not item.get("managed") and key_id(item["key"]) == identifier for item in keys()):
            raise Problem("Chave indisponível.")
        write_keys([item for item in stored_keys() if key_id(item["key"]) != identifier])


def usage():
    from . import db
    with db.connect() as conn:
        counts = {row["key_id"]: row["n"] for row in conn.execute("""
            SELECT key_id, count(*) AS n FROM youtube_requests
            WHERE at > now()-interval '24 hours' GROUP BY key_id""")}
    result = []
    for item in keys():
        identifier = key_id(item["key"])
        result.append(dict(id=identifier, suffix=item["key"][-4:], note=item["note"],
                           managed=item.get("managed", False), count=counts.pop(identifier, 0)))
    return dict(keys=result, other=sum(counts.values()))


def next_key(conn):
    last = lock_keys(conn)
    entries = keys()
    if not entries:
        raise Problem("Configure a chave da API do YouTube em Configurações.")
    ids = [key_id(item["key"]) for item in entries]
    index = (ids.index(last)+1) % len(ids) if last in ids else 0
    conn.execute("UPDATE youtube_rotation SET last_id=%s WHERE singleton", (ids[index],))
    return entries[index]["key"]


def parse_target(value):
    raw = value.strip()
    if re.fullmatch(r"UC[\w-]{22}", raw, re.ASCII):
        return "id", raw
    if re.fullmatch(r"[a-zA-Z0-9_-]{11}", raw):
        return "video", raw
    if raw.startswith("@"):
        path = [raw]
    else:
        try:
            url = urlsplit(raw if "://" in raw else "https://" + raw)
            host = url.hostname or ""
        except ValueError:
            host = ""
        if host not in {"www.youtube.com", "youtube.com", "m.youtube.com",
                        "music.youtube.com", "youtu.be", "www.youtu.be"}:
            raise Problem("Use @nome, um ID ou um link de canal ou vídeo do YouTube.")
        path = [unquote(p) for p in url.path.split("/") if p]
        if host.endswith("youtu.be"):
            path.insert(0, "shorts")
        if path[:1] == ["watch"]:
            path = ["shorts", parse_qs(url.query).get("v", [""])[0]]
    if path and re.fullmatch(r"@[^\s/?#&]{1,100}", path[0]):
        return "forHandle", path[0]
    if len(path) > 1:
        kind, item = path[:2]
        if kind == "channel" and re.fullmatch(r"UC[a-zA-Z0-9_-]{22}", item):
            return "id", item
        if kind == "user" and re.fullmatch(r"[\w.-]{1,100}", item):
            return "forUsername", item
        if kind in ("shorts", "embed", "live") and re.fullmatch(r"[a-zA-Z0-9_-]{11}", item):
            return "video", item
    raise Problem("Link inválido. Para um canal, experimente usar o @nome.")


def api(resource, part, *, key=None, page=False, **params):
    # Count attempts independently of the collection transaction, including API errors.
    from . import db
    with db.connect() as conn:
        key = key or next_key(conn)
        conn.execute("INSERT INTO youtube_requests (key_id) VALUES (%s)", (key_id(key),))
    try:
        response = requests.get(
            f"https://www.googleapis.com/youtube/v3/{resource}",
            params={"part": part, **params}, headers={"X-Goog-Api-Key": key},
            timeout=(4, 12), allow_redirects=False,
        )
        data = response.json()
    except (requests.RequestException, ValueError):
        raise Problem("Falha na conexão com o YouTube. Tente novamente.") from None
    if response.status_code != 200:
        error = data.get("error", {})
        reasons = {e.get("reason") for e in error.get("errors", [])}
        if reasons & {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded"} or response.status_code == 429:
            raise Problem("Cota do YouTube atingida. Tente mais tarde.")
        if "commentsDisabled" in reasons:
            raise Problem("Comentários desativados no YouTube.")
        if "playlistNotFound" in reasons:
            return []
        if response.status_code in (400, 401, 403):
            raise Problem("O YouTube recusou a consulta. Confira a chave e a ativação da YouTube Data API v3.")
        raise Problem("YouTube indisponível. Tente novamente mais tarde.")
    return data if page else data.get("items", [])


def thumbnail(snippet):
    images = snippet.get("thumbnails", {})
    for size in ("medium", "default", "high"):
        url = images.get(size, {}).get("url", "")
        if url.startswith(("https://i.ytimg.com/", "https://yt3.ggpht.com/", "https://yt3.googleusercontent.com/")):
            return url
    return ""


def channel_info(kind, value):
    pinned = None
    if kind == "video":
        videos = api("videos", "snippet", id=value)
        if not videos:
            raise Problem("Vídeo não encontrado ou privado.")
        pinned, kind, value = value, "id", videos[0]["snippet"]["channelId"]
    channels = api("channels", "snippet,contentDetails,statistics", **{kind: value})
    if not channels:
        raise Problem("Canal não encontrado. Verifique o endereço ou @nome.")
    return channels[0], pinned


def uploads(playlist, limit=None):
    token = None
    while limit is None or limit > 0:
        result = api("playlistItems", "contentDetails", page=True, playlistId=playlist,
                     maxResults=min(limit or 50, 50), pageToken=token)
        if isinstance(result, list):
            result = {"items": result}
        items = result.get("items", [])
        yield from (i["contentDetails"]["videoId"] for i in items)
        token = result.get("nextPageToken")
        if not token or not items:
            break
        if limit is not None:
            limit -= len(items)


def video_batches(channel, ids):
    for i in range(0, len(ids), 50):
        videos = api("videos", "snippet,statistics", id=",".join(ids[i:i+50]))
        yield [v for v in videos if v["snippet"]["channelId"] == channel["id"]]
