import os
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

import psycopg
from psycopg.rows import dict_row

from . import youtube as yt

TZ = ZoneInfo(os.getenv("TZ", "America/Sao_Paulo"))
INTERVALS = (1, 2, 3, 4, 6, 8, 12, 24, 48, 72, 168)


def connect():
    return psycopg.connect(dbname=os.environ["POSTGRES_DB"], user=os.environ["POSTGRES_USER"],
                           password=os.environ["POSTGRES_PASSWORD"], row_factory=dict_row,
                           connect_timeout=5, options="-c timezone=UTC")


def init():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(14576311)")
        db.execute("""
        CREATE TABLE IF NOT EXISTS channels (
          id text PRIMARY KEY, title text NOT NULL, handle text, image text,
          hours int NOT NULL CHECK(hours BETWEEN 1 AND 168),
          last_at timestamptz NOT NULL, next_at timestamptz NOT NULL
        );
        CREATE TABLE IF NOT EXISTS channel_groups (
          id serial PRIMARY KEY, name text NOT NULL CHECK(length(name) BETWEEN 1 AND 50)
        );
        CREATE UNIQUE INDEX IF NOT EXISTS group_names ON channel_groups(lower(name));
        ALTER TABLE channels ADD COLUMN IF NOT EXISTS group_id int REFERENCES channel_groups ON DELETE SET NULL;
        CREATE TABLE IF NOT EXISTS youtube_requests (at timestamptz NOT NULL DEFAULT now());
        CREATE INDEX IF NOT EXISTS requests_at ON youtube_requests(at);
        CREATE TABLE IF NOT EXISTS videos (
          id text PRIMARY KEY, channel text NOT NULL REFERENCES channels ON DELETE CASCADE,
          title text NOT NULL, image text, published timestamptz, seen timestamptz NOT NULL,
          pinned boolean NOT NULL DEFAULT false
        );
        CREATE TABLE IF NOT EXISTS samples (
          channel text NOT NULL REFERENCES channels ON DELETE CASCADE,
          video text NOT NULL DEFAULT '', at timestamptz NOT NULL,
          views bigint, subscribers bigint, uploads bigint, likes bigint, comments bigint,
          PRIMARY KEY (channel, video, at)
        );
        CREATE TABLE IF NOT EXISTS runs (
          channel text NOT NULL REFERENCES channels ON DELETE CASCADE,
          at timestamptz NOT NULL, origin text NOT NULL, count int, error text,
          PRIMARY KEY (channel, at)
        );
        ALTER TABLE channels ADD COLUMN IF NOT EXISTS mode text NOT NULL DEFAULT 'recent',
          ADD COLUMN IF NOT EXISTS recent int NOT NULL DEFAULT 12;
        ALTER TABLE videos ADD COLUMN IF NOT EXISTS paused boolean NOT NULL DEFAULT false,
          ADD COLUMN IF NOT EXISTS cadence int,
          ADD COLUMN IF NOT EXISTS due timestamptz,
          ADD COLUMN IF NOT EXISTS included boolean NOT NULL DEFAULT true,
          ADD COLUMN IF NOT EXISTS comment_due timestamptz DEFAULT now(),
          ADD COLUMN IF NOT EXISTS comment_error text;
        ALTER TABLE channels ADD COLUMN IF NOT EXISTS launch_days int NOT NULL DEFAULT 7,
          ADD COLUMN IF NOT EXISTS launch_since timestamptz NOT NULL DEFAULT now(),
          ADD COLUMN IF NOT EXISTS discover_at timestamptz NOT NULL DEFAULT now();
        ALTER TABLE videos ADD COLUMN IF NOT EXISTS auto_until timestamptz,
          ADD COLUMN IF NOT EXISTS thumb_due timestamptz DEFAULT now();
        CREATE TABLE IF NOT EXISTS artwork (
          id bigserial PRIMARY KEY, video text REFERENCES videos ON DELETE CASCADE,
          fingerprint text NOT NULL, picture bytea NOT NULL, UNIQUE(video,fingerprint)
        );
        CREATE TABLE IF NOT EXISTS sightings (
          art bigint REFERENCES artwork ON DELETE CASCADE, at timestamptz NOT NULL, PRIMARY KEY(art,at)
        );
        CREATE INDEX IF NOT EXISTS sightings_time ON sightings(at);
        CREATE TABLE IF NOT EXISTS messages (
          id text PRIMARY KEY, video text NOT NULL REFERENCES videos ON DELETE CASCADE,
          author text, content text, published timestamptz, seen timestamptz, parent text
        );
        CREATE INDEX IF NOT EXISTS messages_video ON messages(video,published);
        CREATE TABLE IF NOT EXISTS reach (
          video text REFERENCES videos ON DELETE CASCADE, start_date date, end_date date,
          total bigint, searches bigint, PRIMARY KEY(video,start_date,end_date)
        );
        CREATE OR REPLACE FUNCTION notify_dashboard() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF TG_TABLE_NAME = 'youtube_requests' THEN
            PERFORM pg_notify('channelfy_events', 'request');
          ELSIF TG_TABLE_NAME = 'runs' THEN
            PERFORM pg_notify('channelfy_events', 'channel:' || NEW.channel);
          ELSE
            PERFORM pg_notify('channelfy_events', 'video:' || NEW.id);
          END IF;
          RETURN NEW;
        END $$;
        CREATE OR REPLACE TRIGGER notify_request AFTER INSERT ON youtube_requests
          FOR EACH STATEMENT EXECUTE FUNCTION notify_dashboard();
        CREATE OR REPLACE TRIGGER notify_run AFTER INSERT ON runs
          FOR EACH ROW EXECUTE FUNCTION notify_dashboard();
        CREATE OR REPLACE TRIGGER notify_video AFTER UPDATE OF comment_due, thumb_due ON videos
          FOR EACH ROW WHEN ((NEW.comment_due IS NULL AND OLD.comment_due IS NOT NULL)
                            OR (NEW.thumb_due IS NULL AND OLD.thumb_due IS NOT NULL)
                            OR NEW.comment_error IS DISTINCT FROM OLD.comment_error)
          EXECUTE FUNCTION notify_dashboard();
        CREATE INDEX IF NOT EXISTS samples_time ON samples(at);
        """)


def now():
    return datetime.now(timezone.utc)


def validate_hours(value):
    if type(value) is not int or value not in INTERVALS:
        raise yt.Problem("Escolha um dos intervalos de coleta.")
    return value


def lock(db, channel_id):
    if not db.execute("SELECT pg_try_advisory_xact_lock(hashtext(%s)) AS ok", (channel_id,)).fetchone()["ok"]:
        raise yt.Problem("Já existe uma coleta em andamento. Aguarde um instante.")


def collect(*, target=None, hours=24, channel_id=None, scheduled=False):
    """One transaction per run. PostgreSQL serializes manual and scheduled writers."""
    origin = "Automática" if scheduled else "Manual"
    with connect() as db:
        if target is not None:
            validate_hours(hours)
            info, pin = yt.channel_info(*yt.parse_target(target))
            channel_id = info["id"]
            origin = "Cadastro"
        lock(db, channel_id)
        current = db.execute("SELECT *, next_at <= now() AS due FROM channels WHERE id=%s",
                             (channel_id,)).fetchone()
        if target is None:
            if not current:
                raise yt.Problem("Canal não encontrado.")
            if scheduled and not current["due"]:
                return
            try:
                info, pin = yt.channel_info("id", channel_id)
            except yt.Problem as exc:
                db.execute("INSERT INTO runs VALUES (%s,%s,%s,NULL,%s)", (channel_id, now(), origin, str(exc)))
                db.execute("""UPDATE channels SET next_at=now()+hours*interval '1 hour'
                              WHERE id=%s""", (channel_id,))
                return {"id": channel_id, "error": str(exc)}
        elif current and not pin:
            raise yt.Problem("Este canal já está cadastrado.")
        at = now()
        snippet, stats = info["snippet"], info.get("statistics", {})
        db.execute("""
          INSERT INTO channels (id,title,handle,image,hours,last_at,next_at,recent,discover_at) VALUES (%s,%s,%s,%s,%s,%s,%s::timestamptz + %s * interval '1 hour',%s,now()+interval '1 hour')
          ON CONFLICT(id) DO UPDATE SET title=excluded.title, handle=excluded.handle,
            image=excluded.image, last_at=excluded.last_at, next_at=excluded.next_at
        """, (channel_id, snippet["title"], snippet.get("customUrl", ""), yt.thumbnail(snippet),
              hours, at, at, current["hours"] if current else hours, yt.RECENT))
        db.execute("""INSERT INTO samples (channel,at,views,subscribers,uploads)
                      VALUES (%s,%s,%s,%s,%s)""",
                   (channel_id, at, stats.get("viewCount"),
                    None if stats.get("hiddenSubscriberCount") else stats.get("subscriberCount"),
                    stats.get("videoCount")))
        pinned = {v["id"] for v in db.execute("SELECT id FROM videos WHERE channel=%s AND pinned", (channel_id,))}
        if pin:
            pinned.add(pin)
        error = None
        saved = set()
        try:
            mode = current["mode"] if current else "recent"
            limit = current["recent"] if current else yt.RECENT
            playlist = info["contentDetails"]["relatedPlaylists"]["uploads"]
            recent = [] if mode == "selected" else list(yt.uploads(playlist, None if mode == "all" else limit))
            db.execute("UPDATE videos SET included=(id=ANY(%s)) WHERE channel=%s", (recent, channel_id))
            excluded = {v["id"] for v in db.execute(
                "SELECT id FROM videos WHERE channel=%s AND (paused OR cadence IS NOT NULL)", (channel_id,))}
            ids = [i for i in dict.fromkeys(recent + sorted(pinned)) if i not in excluded or i == pin]
            for batch in yt.video_batches(info, ids):
                save_videos(db, channel_id, batch, pinned)
                saved.update(v["id"] for v in batch)
            if pin in saved:
                db.execute("UPDATE videos SET paused=false,auto_until=NULL, included=(id=ANY(%s)) WHERE id=%s", (recent,pin))
            if pin and pin not in saved:
                error = "Canal salvo. O vídeo solicitado ficou indisponível."
        except yt.Problem as exc:
            # Preserve the channel and all successful batches when a later request fails.
            error = f"Canal salvo. Falha nos vídeos. {exc}"
        db.execute("INSERT INTO runs VALUES (%s,%s,%s,%s,%s)", (channel_id, at, origin, len(saved), error))
        return {"id": channel_id, "video": pin if pin in saved else None, "error": error, "count": len(saved)}


def save_videos(db, channel_id, videos, pinned):
    video_at = now()
    rule = db.execute("SELECT launch_days, launch_since FROM channels WHERE id=%s",(channel_id,)).fetchone()
    for v in videos:
        s, st = v["snippet"], v.get("statistics", {})
        release = datetime.fromisoformat(s["publishedAt"]) if s.get("publishedAt") else None
        days = rule["launch_days"]
        expiry = None
        if days and release and rule["launch_since"] <= release <= video_at and v["id"] not in pinned:
            expiry = release + timedelta(days=days)
        db.execute("""
          INSERT INTO videos (id,channel,title,image,published,seen,pinned,auto_until,cadence,due)
          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
          ON CONFLICT(id) DO UPDATE SET title=excluded.title,image=excluded.image,
              seen=excluded.seen,pinned=excluded.pinned,
              due=excluded.seen+videos.cadence*interval '1 hour',
              thumb_due=coalesce(videos.thumb_due,now()),
              comment_due=coalesce(videos.comment_due,now())
        """, (v["id"], channel_id, s["title"], yt.thumbnail(s), s.get("publishedAt"),
              video_at, v["id"] in pinned, expiry,1 if expiry else None,
              video_at+timedelta(hours=1) if expiry else None))
        db.execute("""INSERT INTO samples (channel,video,at,views,likes,comments)
                      VALUES (%s,%s,%s,%s,%s,%s)""",
                   (channel_id, v["id"], video_at, st.get("viewCount"),
                    st.get("likeCount"), st.get("commentCount")))


def purge():
    with connect() as db:
        db.execute("""UPDATE videos SET paused=true,cadence=NULL,due=NULL,pinned=false
                      WHERE auto_until <= now() AND NOT paused""")
        db.execute("DELETE FROM youtube_requests WHERE at < now()-interval '24 hours'")
        db.execute("DELETE FROM sightings WHERE at < now()-interval '28 days'")
        db.execute("DELETE FROM artwork a WHERE NOT EXISTS(SELECT 1 FROM sightings WHERE art=a.id)")
        for table, column in (("messages","seen"), ("samples", "at"), ("runs", "at"), ("videos", "seen"), ("channels", "last_at")):
            db.execute(f"DELETE FROM {table} WHERE {column} < now() - interval '28 days'")


def individual(channel):
    with connect() as conn:
        lock(conn, channel)
        ids = [v["id"] for v in conn.execute("""
          SELECT id FROM videos WHERE channel=%s AND NOT paused AND cadence IS NOT NULL
            AND due<=now() ORDER BY due LIMIT 50""", (channel,))]
        if not ids:
            return
        error, batch = None, []
        try:
            batch = next(yt.video_batches({"id": channel}, ids))
            pins = {v["id"] for v in conn.execute("SELECT id FROM videos WHERE id=ANY(%s) AND pinned",(ids,))}
            save_videos(conn, channel, batch, pins)
            if len(batch) < len(ids):
                error = "Um ou mais vídeos ficaram indisponíveis."
        except yt.Problem as exc:
            error = str(exc)
        conn.execute("UPDATE videos SET due=now()+cadence*interval '1 hour' WHERE id=ANY(%s)", (ids,))
        conn.execute("INSERT INTO runs VALUES (%s,%s,'Vídeos',%s,%s)", (channel,now(),len(batch),error))


def comments():
    # A bounded queue, independent of the channel scan. Retry failures later.
    for _ in range(3):
        with connect() as conn:
            v = conn.execute("""SELECT id FROM videos WHERE NOT paused AND (pinned OR included OR auto_until>now())
              AND comment_due<=now() ORDER BY comment_due,seen DESC LIMIT 1 FOR UPDATE SKIP LOCKED""").fetchone()
            if not v:
                return
            error = None
            try:
                threads = yt.api("commentThreads", "snippet,replies", videoId=v["id"],
                                 textFormat="plainText", order="time", maxResults=100)
                for thread in threads:
                    for item in [thread["snippet"]["topLevelComment"], *thread.get("replies",{}).get("comments",[])]:
                        s = item["snippet"]
                        conn.execute("""INSERT INTO messages VALUES (%s,%s,%s,%s,%s,now(),%s)
                          ON CONFLICT(id) DO UPDATE SET content=excluded.content,
                          author=excluded.author, seen=now()""",
                          (item["id"],v["id"],s.get("authorDisplayName"),s.get("textDisplay",""),
                           s["publishedAt"],s.get("parentId")))
            except yt.Problem as exc:
                error = str(exc)
            conn.execute("""UPDATE videos SET comment_error=%s,
                comment_due=CASE WHEN %s THEN now()+interval '24 hours' ELSE NULL END WHERE id=%s""",
                (error,bool(error),v["id"]))
            if error and "Cota" in error:
                return


def discover(channel):
    """Scan recent uploads separately so even a daily channel can track new releases hourly."""
    with connect() as conn:
        lock(conn, channel)
        rule = conn.execute("""UPDATE channels SET discover_at=now()+interval '1 hour'
            WHERE id=%s AND launch_days>0 AND discover_at<=now()
            RETURNING launch_since,launch_days""", (channel,)).fetchone()
        if not rule:
            return
        at = now()
        try:
            found = yt.api("channels","contentDetails",id=channel)
            if not found:
                raise yt.Problem("Canal indisponível para consulta de lançamentos.")
            info = found[0]
            playlist = info["contentDetails"]["relatedPlaylists"]["uploads"]
            token, candidates = None, set()
            start = max(rule["launch_since"], at-timedelta(days=rule["launch_days"]))
            while True:
                page = yt.api("playlistItems","contentDetails",playlistId=playlist,
                              maxResults=50,pageToken=token,page=True)
                if isinstance(page,list):
                    page = {"items":page}
                recent = False
                for item in page.get("items",[]):
                    details = item["contentDetails"]
                    published = details.get("videoPublishedAt")
                    if published and start <= datetime.fromisoformat(published) <= at:
                        candidates.add(details["videoId"])
                        recent = True
                token = page.get("nextPageToken")
                if not token or not recent:
                    break
            if not candidates:
                return
            candidates.difference_update(v["id"] for v in conn.execute(
                "SELECT id FROM videos WHERE id=ANY(%s)",(list(candidates),)))
            for batch in yt.video_batches(info,sorted(candidates)):
                save_videos(conn,channel,batch,set())
                conn.execute("INSERT INTO runs VALUES (%s,%s,'Lançamentos',%s,NULL)",(channel,now(),len(batch)))
        except yt.Problem as exc:
            conn.execute("INSERT INTO runs VALUES (%s,%s,'Lançamentos',NULL,%s)",(channel,at,str(exc)))
