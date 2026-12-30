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
    except (ValueError, OverflowError):
        raise yt.Problem("Informe datas válidas.") from None
    if not start <= end <= today:
        raise yt.Problem("Selecione um período válido até hoje.")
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


def rankings(conn, now, channel=None, example=False):
    """Rank cumulative totals and the last ten releases with launch data."""
    launches = defaultdict(list)
    top = []
    if example:
        channels, videos, _ = demo.data(now)
        cid = channels[0]["id"]
        points = defaultdict(list)
        for row in demo.observations(now, now-timedelta(days=56), now+timedelta(days=1)):
            points[row["video"]].append(row)
        for v in sorted(videos, key=lambda v: v["published"], reverse=True):
            samples = points[v["id"]]
            if samples:
                top.append(serialize({**v, **samples[-1]}))
            cutoff = v["published"] + timedelta(days=channels[0]["launch_days"])
            early = [r for r in samples if r["at"] <= cutoff]
            if early:
                launches[cid].append(serialize({**v, **early[-1]}))
        top.sort(key=lambda v: -v["views"])
    else:
        for row in conn.execute("""
            SELECT c.id AS channel, ranked.* FROM channels c
            CROSS JOIN LATERAL (
                SELECT v.id, v.title, v.image, v.published, last_read.*
                FROM videos v CROSS JOIN LATERAL (
                    SELECT at, views, likes, comments FROM samples
                    WHERE channel=c.id AND video=v.id AND views IS NOT NULL
                      AND at BETWEEN v.published AND v.published+c.launch_days*interval '1 day'
                      AND at<=%s ORDER BY at DESC LIMIT 1
                ) last_read
                WHERE v.channel=c.id AND v.published<=%s
                ORDER BY v.published DESC, v.id LIMIT 10
            ) ranked WHERE c.launch_days>0 AND c.id=coalesce(%s,c.id)
            ORDER BY ranked.published DESC, ranked.id
        """, (now, now, channel)):
            launches[row["channel"]].append(serialize(row))
        if channel:
            top = [serialize(r) for r in conn.execute("""
                SELECT v.id, v.title, v.image, v.published, last_read.*
                FROM videos v CROSS JOIN LATERAL (
                    SELECT at, views, likes, comments FROM samples
                    WHERE channel=v.channel AND video=v.id AND views IS NOT NULL AND at<=%s
                    ORDER BY at DESC LIMIT 1
                ) last_read
                WHERE v.channel=%s AND (v.published IS NULL OR v.published<=%s)
                ORDER BY last_read.views DESC, v.published DESC NULLS LAST, v.id LIMIT 10
            """, (now, channel, now))]
    for cid, releases in launches.items():
        launches[cid] = sorted(releases[:10], key=lambda v: -v["views"])
    return top[:10], launches


def load(args, detail=False, include_comments=False, comparison=False):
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
            cutoff = now - timedelta(days=7)
            if example:
                rows = demo.observations(now, cutoff, now+timedelta(days=1))
                recent[demo.CHANNEL_ID] = [r for r in rows if not r["video"]]
                latest = {r["video"]: r for r in rows if r["video"]}
                averages = {demo.CHANNEL_ID: {
                    key: sum(r[key] for r in latest.values()) / len(latest)
                    for key in ("likes", "comments")
                }}
            else:
                # Each counter may be unavailable on a different snapshot.
                averages = {r["channel"]: r for r in conn.execute("""
                    SELECT v.channel, avg(l.likes)::float8 AS likes, avg(c.comments)::float8 AS comments
                    FROM videos v LEFT JOIN LATERAL (
                        SELECT likes FROM samples WHERE channel=v.channel AND video=v.id
                        AND likes IS NOT NULL ORDER BY at DESC LIMIT 1
                    ) l ON true LEFT JOIN LATERAL (
                        SELECT comments FROM samples WHERE channel=v.channel AND video=v.id
                        AND comments IS NOT NULL ORDER BY at DESC LIMIT 1
                    ) c ON true GROUP BY v.channel""")}
                for row in conn.execute("""
                    SELECT c.id, s.at, s.views, s.subscribers, s.uploads
                    FROM channels c CROSS JOIN LATERAL (
                        SELECT at, views, subscribers, uploads FROM samples
                        WHERE channel=c.id AND video='' ORDER BY at DESC LIMIT 28
                    ) s ORDER BY s.at"""):
                    recent[row["id"]].append(row)
            if example:
                baselines = {demo.CHANNEL_ID: next(r for r in recent[demo.CHANNEL_ID] if r["at"] >= cutoff)}
            else:
                baselines = {r["id"]: r for r in conn.execute("""
                    SELECT c.id, s.at, s.views FROM channels c CROSS JOIN LATERAL (
                        SELECT at, views FROM samples WHERE channel=c.id AND video=''
                        AND at >= %s ORDER BY at LIMIT 1
                    ) s""", (cutoff,))}
            _, launches = rankings(conn, now, example=example)
            for ch in config["channels"]:
                releases = launches[ch["id"]]
                ch["launch_leader"] = releases[0] if releases else None
                ch["launch_count"] = len(releases)
                series = recent[ch["id"]][-28:]
                ch["summary"] = serialize(series[-1]) if series else {}
                means = averages.get(ch["id"], {})
                ch["likes_per_video"] = means.get("likes")
                ch["comments_per_video"] = means.get("comments")
                base = baselines.get(ch["id"])
                ch["growth"] = None
                if (series and base and base["views"] and series[-1]["views"] is not None
                        and base["at"] < series[-1]["at"]):
                    ch["growth"] = (series[-1]["views"] - base["views"]) / base["views"]
                ch["trend"] = [s["views"] for s in series]
            config.update(labels=LABELS, video="", channel=selected if selected in recent else "")
            return config
        if not channels and not selected:
            return config
        if selected not in [c["id"] for c in channels]:
            raise yt.Problem("Canal não encontrado.")
        if comparison and not example:
            rows = conn.execute("""
                SELECT v.id,v.title,v.image,v.published,v.channel,c.title AS creator,
                       latest.*,thumb.thumbnail_id
                FROM videos v JOIN channels c ON c.id=v.channel
                CROSS JOIN LATERAL (
                    SELECT at,views,likes,comments FROM samples
                    WHERE video=v.id AND at>=%s AND at<%s ORDER BY at DESC LIMIT 1
                ) latest
                LEFT JOIN LATERAL (
                    SELECT a.id AS thumbnail_id FROM artwork a JOIN sightings s ON s.art=a.id
                    WHERE a.video=v.id AND s.at>=%s AND s.at<%s ORDER BY s.at DESC LIMIT 1
                ) thumb ON true
                ORDER BY v.channel=%s DESC,c.title,v.published DESC
            """,(first,stop,first,stop,selected)).fetchall()
            return dict(config, videos=[serialize(r) for r in rows], labels=LABELS, catalog=[])
        if not video and not detail:
            config["top_videos"], launches = rankings(conn, now, selected, example)
            config["launches"] = launches[selected]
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
    if comparison and example:
        for item in items:
            item["creator"] = channels[0]["title"]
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
