import logging
import time
from . import db, thumbnails
from threading import Thread


def tick():
    db.pause_expired_tracking()
    with db.connect() as conn:
        due = conn.execute("SELECT id FROM channels WHERE next_at <= now() ORDER BY next_at").fetchall()
    for channel in due:
        try:
            db.collect(channel_id=channel["id"], scheduled=True)
        except Exception:
            logging.exception("Falha na coleta de %s", channel["id"])


    with db.connect() as conn:
        pending = conn.execute("""SELECT DISTINCT channel FROM videos WHERE NOT paused
                                  AND cadence IS NOT NULL AND due<=now()""").fetchall()
        launches = conn.execute("""SELECT id FROM channels WHERE launch_days>0
                                  AND discover_at<=now()""").fetchall()
    for c in launches:
        try:
            db.discover(c["id"])
        except Exception:
            logging.exception("Falha ao buscar lançamentos")
    for row in pending:
        db.individual(row["channel"])


if __name__ == "__main__":
    db.init()
    Thread(target=thumbnails.run,daemon=True).start()
    while True:
        try:
            tick()
            db.comments()
        except Exception:
            logging.exception("Falha ao verificar coletas pendentes")
        time.sleep(30)
