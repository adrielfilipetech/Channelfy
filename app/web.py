import io
from urllib.parse import urlsplit

from flask import Flask, request, jsonify, render_template, send_file
import psycopg
from . import db, history, youtube as yt, reports

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 4096
db.init()


@app.before_request
def protect():
    if request.host.split(":")[0] not in {"localhost", "127.0.0.1"}:
        return "Acesso somente pelo servidor local", 403
    if request.method != "GET" and request.method != "HEAD":
        origin = request.headers.get("Origin")
        if not request.is_json or (origin and urlsplit(origin).netloc != request.host):
            return jsonify(error="Origem ou formato inválido."), 403


@app.after_request
def headers(response):
    response.headers["Cache-Control"] = "no-store" if not request.path.startswith("/static/") else "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; object-src 'none'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data: https://i.ytimg.com "
        "https://yt3.ggpht.com https://yt3.googleusercontent.com")
    return response


@app.errorhandler(yt.Problem)
def invalid(error):
    return jsonify(error=str(error)), 400


@app.errorhandler(psycopg.Error)
def database_error(error):
    app.logger.error("PostgreSQL: %s", type(error).__name__)
    return jsonify(error="Erro de acesso ao banco de dados."), 503


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise yt.Problem("Dados inválidos.")
    return data


@app.get("/")
def home():
    return render_template("index.html")


@app.get("/health")
def health():
    with db.connect() as conn:
        conn.execute("SELECT 1")
    return {"ok": True}


@app.get("/api/dashboard")
def dashboard():
    return history.load(request.args)


@app.get("/api/keys")
def key_usage():
    return yt.usage()


@app.delete("/api/keys/<identifier>")
def remove_key(identifier):
    yt.remove_key(identifier)
    return {"ok": True}


@app.post("/api/key")
def key():
    yt.save_key(str(body().get("key", "")).strip(), body().get("note", ""))
    return {"ok": True}


@app.post("/api/groups")
def create_group():
    name = body().get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 50:
        raise yt.Problem("Nome de grupo inválido.")
    with db.connect() as conn:
        group = conn.execute("""INSERT INTO channel_groups(name) VALUES (%s)
            ON CONFLICT DO NOTHING RETURNING id,name""", (name.strip(),)).fetchone()
        if not group:
            raise yt.Problem("Este grupo já existe.")
        return group


@app.delete("/api/groups/<int:group>")
def delete_group(group):
    with db.connect() as conn:
        conn.execute("DELETE FROM channel_groups WHERE id=%s", (group,))
    return {"ok": True}


@app.post("/api/channels")
def add():
    data = body()
    return db.collect(target=str(data.get("target", "")), hours=data.get("hours"))


@app.post("/api/channels/<channel>/collect")
def collect(channel):
    return db.collect(channel_id=channel)


@app.route("/api/channels/<channel>", methods=["PATCH", "DELETE"])
def edit(channel):
    with db.connect() as conn:
        db.lock(conn, channel)
        if request.method == "DELETE":
            result = conn.execute("DELETE FROM channels WHERE id=%s", (channel,))
        elif "group_id" in body():
            group = body()["group_id"]
            if group is not None and (type(group) is not int or not conn.execute(
                    "SELECT 1 FROM channel_groups WHERE id=%s FOR KEY SHARE", (group,)).fetchone()):
                raise yt.Problem("Grupo inválido.")
            result = conn.execute("UPDATE channels SET group_id=%s WHERE id=%s", (group, channel))
        elif "launch_days" in body():
            days = body()["launch_days"]
            if type(days) is not int or days not in (0,1,7,15,30):
                raise yt.Problem("Escolha uma duração válida.")
            result = conn.execute("""UPDATE channels SET launch_days=%s,discover_at=now(),
                launch_since=CASE WHEN launch_days=0 THEN now() ELSE launch_since END
                WHERE id=%s""",(days,channel))
            conn.execute("""UPDATE videos SET auto_until=published+%s*interval '1 day',
                          paused=published+%s*interval '1 day'<=now()
                          WHERE channel=%s AND auto_until>now() AND NOT pinned AND NOT paused""",(days,days,channel))
        elif "mode" in body():
            mode, recent = body()["mode"], body().get("recent")
            if mode not in ("all","selected","recent") or type(recent) is not int or not 1 <= recent <= 5000:
                raise yt.Problem("Confira o modo e a quantidade de vídeos.")
            result = conn.execute("UPDATE channels SET mode=%s,recent=%s,next_at=now() WHERE id=%s",
                                  (mode,recent,channel))
            if result.rowcount:
                conn.execute("UPDATE videos SET included=false WHERE channel=%s", (channel,))
        else:
            hours = db.validate_hours(body().get("hours"))
            result = conn.execute("""UPDATE channels SET hours=%s, next_at=last_at+%s*interval '1 hour'
                                  WHERE id=%s""", (hours, hours, channel))
        if not result.rowcount:
            raise yt.Problem("Canal não encontrado.")
    return {"ok": True}


@app.patch("/api/videos/<video>")
def pin(video):
    data = body()
    if type(data.get("pinned")) is not bool or not isinstance(data.get("channel"), str):
        raise yt.Problem("Estado inválido.")
    with db.connect() as conn:
        db.lock(conn, data["channel"])
        if "paused" in data:
            cadence = data.get("cadence")
            if cadence is not None:
                db.validate_hours(cadence)
            if type(data["paused"]) is not bool:
                raise yt.Problem("Estado inválido.")
            days = data.get("days")
            keep = data.get("keep_until") is True
            if days is not None or keep:
                if data["paused"] or not data["pinned"] or cadence is None:
                    raise yt.Problem("Escolha a frequência do rastreamento.")
                if days is not None and (keep or type(days) is not int or not 1 <= days <= 3650):
                    raise yt.Problem("Informe de 1 a 3650 dias.")
            result = conn.execute("""UPDATE videos SET
                auto_until=CASE WHEN %s THEN auto_until ELSE now()+%s::int*interval '1 day' END,
                pinned=%s,paused=%s,cadence=%s,
                due=CASE WHEN %s THEN now() ELSE seen+%s::int*interval '1 hour' END,
                comment_due=now()
                WHERE id=%s AND channel=%s AND (NOT %s OR auto_until>now())""",
                (keep,days,data["pinned"],data["paused"],cadence,days is not None,
                 cadence,video,data["channel"],keep))
        else:
            result = conn.execute("UPDATE videos SET pinned=%s WHERE id=%s AND channel=%s",
                                  (data["pinned"], video, data["channel"]))
        if not result.rowcount:
            raise yt.Problem("Vídeo não encontrado.")
    return {"ok": True}


@app.get("/api/export/<fmt>")
def export(fmt):
    if fmt not in reports.FORMATS:
        raise yt.Problem("Formato inválido.")
    include = request.args.get("comments") == "1"
    data = history.load(request.args, detail=fmt == "xlsx", include_comments=include)
    if not data.get("latest"):
        raise yt.Problem("Não há coletas no período selecionado.")
    metric = request.args.get("metric", "views")
    if metric not in data["metrics"]:
        raise yt.Problem("Métrica inválida.")
    writer, mime = reports.FORMATS[fmt]
    suffix = ""
    if "discussion" in data:
        suffix = "-comentarios"
        if fmt == "png":
            writer, mime, fmt = reports.png_bundle, "application/zip", "zip"
    name = f"channelfy-{data['video'] or data['channel']}-{data['start']}-{data['end']}{suffix}.{fmt}"
    return send_file(io.BytesIO(writer(data, metric)), as_attachment=True, download_name=name, mimetype=mime)


@app.post("/api/videos/<video>/reach")
def reach(video):
    params = body()
    start, end = history.period({"start":params.get("start"),"end":params.get("end")},
                                db.now().astimezone(db.TZ).date())
    total, searches = params.get("total"), params.get("searches")
    if type(total) is not int or type(searches) is not int or not 0 <= searches <= total < 10**16 or not total:
        raise yt.Problem("Informe o total e quantas dessas impressões vieram da pesquisa.")
    with db.connect() as conn:
        conn.execute('''INSERT INTO reach VALUES (%s,%s,%s,%s,%s)
                      ON CONFLICT(video,start_date,end_date) DO UPDATE SET
                      total=excluded.total, searches=excluded.searches''', (video,start,end,total,searches))
    return {"ok": True}


@app.get("/api/thumbnail/<int:art>")
def thumbnail(art):
    with db.connect() as conn:
        row = conn.execute("SELECT picture FROM artwork WHERE id=%s",(art,)).fetchone()
    if not row:
        return "",404
    return send_file(io.BytesIO(row["picture"]),mimetype="image/jpeg")


@app.get("/api/backups")
def backup_inventory():
    import os
    import re
    import stat

    files = []
    with os.scandir("/backups") as entries:
        for entry in entries:
            if not re.fullmatch(r"(channelfy|youtrack)-[0-9]{4}-[0-9]{2}-[0-9]{2}\.dump", entry.name):
                continue
            try:
                info = entry.stat(follow_symlinks=False)
            except FileNotFoundError:
                continue  # Rotated while listing.
            if stat.S_ISREG(info.st_mode):
                files.append(dict(name=entry.name, bytes=info.st_size))
    files.sort(key=lambda item: item["name"].split("-", 1)[1], reverse=True)
    return jsonify(limit=int(os.environ.get("BACKUP_LIMIT", "2")), files=files)


@app.post("/api/backup")
def backup():
    import os
    import subprocess
    import tempfile
    out = tempfile.TemporaryFile()
    try:
        subprocess.run(["pg_dump","--no-owner","-Fc","-U",os.environ["POSTGRES_USER"],
                        os.environ["POSTGRES_DB"]],env={**os.environ,"PGPASSWORD":os.environ["POSTGRES_PASSWORD"]},
                       check=True,timeout=300,stdout=out)
        out.seek(0)
        subprocess.run(["pg_restore","--list"],stdin=out,check=True,timeout=30,stdout=subprocess.DEVNULL)
        out.seek(0)
    except (OSError,subprocess.SubprocessError):
        out.close()
        raise yt.Problem("Não foi possível gerar e validar o backup.")
    filename=db.now().astimezone(db.TZ).strftime("channelfy-%Y-%m-%d-%H%M%S.dump")
    return send_file(out,mimetype="application/octet-stream",as_attachment=True,download_name=filename)


def public_videos(ids):
    rows = {}
    for start in range(0, len(ids), 50):
        items = yt.api("videos", "snippet,statistics", id=",".join(ids[start:start+50]))
        at = history.local(db.now())
        for item in items:
            snippet = item["snippet"]
            stats = item.get("statistics", {})
            counts = {k: int(stats[field]) if field in stats else None
                      for k, field in (("views","viewCount"), ("likes","likeCount"), ("comments","commentCount"))}
            rows[item["id"]] = dict(id=item["id"], title=snippet["title"], image=yt.thumbnail(snippet),
                                    creator=snippet.get("channelTitle") or snippet["channelId"],
                                    published=snippet.get("publishedAt"), at=at, external=True, **counts)
    if not all(i in rows for i in ids):
        raise yt.Problem("Vídeo indisponível. Verifique o link e a visibilidade do vídeo.")
    return rows


@app.post("/api/comparison-videos")
def lookup_video():
    kind, vid = yt.parse_target(str(body().get("target", "")))
    if kind != "video":
        raise yt.Problem("Informe o link ou ID de um vídeo do YouTube.")
    return public_videos([vid])[vid]


@app.get("/api/comparison-videos")
def comparison_videos():
    return jsonify(history.load(request.args, comparison=True).get("videos", []))


@app.get("/api/compare/<fmt>")
def compare(fmt):
    ids = request.args.getlist("id")
    if fmt not in reports.FORMATS or len(ids)<2 or len(set(ids))!=len(ids):
        raise yt.Problem("Selecione pelo menos 2 vídeos distintos.")
    data = history.load(request.args, comparison=True)
    available = {v["id"]:v for v in data.get("videos",[])}
    external = request.args.getlist("external")
    if external:
        if any(i not in ids or yt.parse_target(i) != ("video", i) for i in external):
            raise yt.Problem("Vídeo inválido.")
        available.update(public_videos(list(dict.fromkeys(external))))
        data["labels"] = history.LABELS
    if not all(i in available for i in ids):
        raise yt.Problem("Seleção indisponível para o período.")
    rows = [available[i] for i in ids]
    if not data["demo"]:
        with db.connect() as conn:
            for row in rows:
                if row.get("thumbnail_id"):
                    image = conn.execute("SELECT picture FROM artwork WHERE id=%s",
                                         (row["thumbnail_id"],)).fetchone()
                    if image:
                        row["picture"] = image["picture"]
    content = reports.comparison(data,rows,fmt)
    return send_file(io.BytesIO(content),as_attachment=True,mimetype=reports.FORMATS[fmt][1],
                     download_name=f"comparacao-{data['start']}-{data['end']}.{fmt}")


@app.get("/api/events")
def events():
    """Postgres delivers notifications only after the collecting transaction commits."""
    def stream():
        with db.connect() as conn:
            conn.autocommit = True
            conn.execute("LISTEN channelfy_events")
            yield "retry: 3000\ndata: ready\n\n"
            while True:
                for notice in conn.notifies(timeout=10, stop_after=1):
                    yield f"data: {notice.payload}\n\n"
                yield ": keepalive\n\n"

    return app.response_class(stream(), mimetype="text/event-stream",
                              headers={"X-Accel-Buffering":"no"})
