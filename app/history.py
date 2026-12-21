from collections import defaultdict
from datetime import date, datetime, timedelta
import os

from . import db, demo, youtube as yt

LABELS = {"views": "Visualizações", "subscribers": "Inscritos", "uploads": "Vídeos publicados",
          "likes": "Curtidas", "comments": "Comentários"}


def period(args, today):
    if args.get("days") in ("1", "7", "14", "28"):
        return today - timedelta(days=int(args["days"])-1), today
    try:
        end = date.fromisoformat(args.get("end") or today.isoformat())
        start = date.fromisoformat(args.get("start") or (end - timedelta(days=27)).isoformat())
    except ValueError:
        raise yt.Problem("Informe datas válidas.") from None
    if not today - timedelta(days=27) <= start <= end <= today:
        raise yt.Problem("Selecione um período dentro dos últimos 28 dias.")
    return start, end


def local(t):
    return t.astimezone(db.TZ).isoformat() if t else None


def serialize(row):
    return {k: local(v) if isinstance(v, datetime) else v for k, v in row.items()}


def group(rows, hourly):
    result = {}
    for row in rows:
        at = row["at"].astimezone(db.TZ)
        key = at.strftime("%Y-%m-%dT%H" if hourly else "%Y-%m-%d")
        result[key] = row
    return list(result.values())


def messages(conn, ids, preview=False):
    # Limit conversations, never individual replies. Keep orphans together.
    rows = conn.execute("""
        WITH grouped AS (
            SELECT id, video, author, content, published, parent,
                   coalesce(parent,id) AS root,
                   max(published) OVER (PARTITION BY video,coalesce(parent,id)) AS activity
            FROM messages WHERE video=ANY(%s)
        ), ordered AS (
            SELECT *, dense_rank() OVER (ORDER BY video,activity DESC,root) AS thread
            FROM grouped
        )
        SELECT id,video,author,content,published,parent,root,thread FROM ordered
        WHERE thread <= %s
        ORDER BY thread, parent IS NOT NULL, published, id
    """, (ids, 100 if preview else 9223372036854775807))
    return [serialize(r) for r in rows]


def load(args, detail=False, include_comments=False):
    now = db.now().astimezone(db.TZ)
    start, end = period(args, now.date())
    days = (end-start).days+1
    first = datetime.combine(start, datetime.min.time(), tzinfo=db.TZ)
    stop = first + timedelta(days=days)
    previous = first - timedelta(days=days)
    has_key = bool(yt.get_key())
    with db.connect() as conn:
        channels = conn.execute("SELECT * FROM channels ORDER BY lower(title),id").fetchall()
        example = not channels and not has_key
        if example:
            channels, videos, runs = demo.data(now)
        selected = args.get("channel") or (channels[0]["id"] if channels else "")
        video = args.get("video", "")
        config = dict(today=now.date().isoformat(), start=start.isoformat(), end=end.isoformat(),
                      zone=str(db.TZ), demo=example, key=has_key, env=bool(os.getenv("YOUTUBE_API_KEY", "").strip()),
                      recent=yt.RECENT, intervals=db.INTERVALS, channel=selected, video=video,
                      channels=[serialize(c) for c in channels], now=local(now))
        config["groups"] = conn.execute("SELECT id,name FROM channel_groups ORDER BY lower(name)").fetchall()
        config["requests24"] = conn.execute("""
            SELECT count(*) AS total FROM youtube_requests WHERE at > now()-interval '24 hours'
        """).fetchone()["total"]
        if args.get("home") == "1" and not detail:
            # The carousel uses one batch of channel snapshots, independent of video filters.
            recent = defaultdict(list)
            if example:
                recent[selected] = [r for r in demo.observations(now, now-timedelta(days=28), now+timedelta(days=1))
                                    if not r["video"]]
            else:
                for row in conn.execute("""
                    SELECT c.id, s.at, s.views, s.subscribers, s.uploads
                    FROM channels c CROSS JOIN LATERAL (
                        SELECT at, views, subscribers, uploads FROM samples
                        WHERE channel=c.id AND video='' ORDER BY at DESC LIMIT 28
                    ) s ORDER BY s.at"""):
                    recent[row["id"]].append(row)
            for ch in config["channels"]:
                series = recent[ch["id"]][-28:]
                ch["summary"] = serialize(series[-1]) if series else {}
                ch["trend"] = [s["views"] for s in series]
            config.update(labels=LABELS, video="", channel=selected if selected in recent else "")
            return config
        if not channels and not selected:
            return config
        if selected not in [c["id"] for c in channels]:
            raise yt.Problem("Canal não encontrado.")
        if example:
            rows = demo.observations(now, previous, stop)
        else:
            if video:
                config["variants"] = [serialize(r) for r in conn.execute("""
                    SELECT a.id, count(*) AS hits, min(s.at) AS first, max(s.at) AS last
                    FROM artwork a JOIN sightings s ON s.art=a.id
                    WHERE a.video=%s AND s.at>=%s AND s.at<%s
                    GROUP BY a.id ORDER BY min(s.at)""",(video,first,stop))]
                config["messages"] = messages(conn, [video], preview=True)
                config["reach"] = conn.execute("""SELECT total, searches FROM reach
                    WHERE video=%s AND start_date=%s AND end_date=%s""",(video,start,end)).fetchone()
            videos = conn.execute("""SELECT v.*, recent.art AS thumbnail_id FROM videos v
                LEFT JOIN LATERAL (
                    SELECT a.id AS art FROM artwork a JOIN sightings s ON a.id=s.art
                    WHERE a.video=v.id AND s.at>=%s AND s.at<%s
                    ORDER BY s.at DESC LIMIT 1
                ) recent ON true
                WHERE v.channel=%s ORDER BY v.published DESC""",(first,stop,selected)).fetchall()
            runs = conn.execute("""SELECT * FROM runs WHERE channel=%s AND at>=%s AND at<%s
                                  ORDER BY at DESC LIMIT 100""",
                                (selected, first, stop)).fetchall()
            rows = conn.execute("""SELECT at,video,views,subscribers,uploads,likes,comments
                                 FROM samples WHERE channel=%s AND at>=%s AND at<%s ORDER BY at""",
                                (selected, previous, stop)).fetchall()
    if video and not any(v["id"] == video for v in videos):
        raise yt.Problem("Vídeo não encontrado.")
    current, prior = defaultdict(list), []
    for row in rows:
        if row["at"] >= first:
            current[row["video"]].append(row)
        elif row["video"] == video:
            prior.append(row)
    items = []
    for v in videos:
        points = current[v["id"]]
        if not points:
            continue
        last = points[-1]
        items.append(serialize(dict(**v, at=last["at"], views=last["views"], comments=last["comments"],
                                    likes=last["likes"], trend=[p["views"] for p in group(points, days==1)])))
    items.sort(key=lambda v: v["views"] if v["views"] is not None else -1, reverse=True)
    metrics = ["views", "likes", "comments"] if video else ["views", "subscribers", "uploads"]
    raw = current[video]
    points = group(raw, days==1)
    config.update(metrics=metrics, labels=LABELS, runs=[serialize(r) for r in runs if first <= r["at"] < stop],
                  videos=items, catalog=[serialize(v) for v in videos],
                  latest=serialize(raw[-1]) if raw else None, count=len(raw),
                  first=serialize(raw[0]) if raw else None,
                  readings=[serialize(p) for p in reversed(raw[-100:])],
                  series=[serialize(p) for p in points],
                  prior=[serialize(p) for p in group(prior, days==1)])
    if include_comments and not example:
        ids = [video] if video else [v["id"] for v in items]
        with db.connect() as conn:
            config["discussion"] = messages(conn, ids)
    if detail:
        config["observations"] = [serialize(r) for r in rows if r["at"]>=first and (not video or r["video"]==video)]
    return config
