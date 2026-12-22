"""Run with docker compose exec -T web python -m unittest discover -s tests -v."""
from datetime import datetime, timedelta
from io import BytesIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import uuid
import zipfile
import xml.etree.ElementTree as ET

from psycopg import sql

from app import db, youtube as yt, worker

CID = "UC" + "x"*22
VID = "aB3456789_-"


class Targets(unittest.TestCase):
    def test_handles_and_ids(self):
        for val in ("@exemplo", "youtube.com/@exemplo/videos", "https://www.youtube.com/@exemplo"):
            self.assertEqual(yt.parse_target(val), ("forHandle", "@exemplo"))
        self.assertEqual(yt.parse_target("youtube.com/channel/"+CID), ("id", CID))
        for url in (VID, f"youtu.be/{VID}?t=30", f"youtube.com/shorts/{VID}",
                    f"https://www.youtube.com/watch?v={VID}&t=40"):
            self.assertEqual(yt.parse_target(url), ("video", VID))
        for val in ["", "https://example.com/@bad", "youtube.com/watch?v=12"]:
            with self.assertRaises(yt.Problem):
                yt.parse_target(val)

    @patch("app.youtube.requests.get")
    @patch("app.db.connect")
    def test_client(self, connect, get):
        get.return_value.status_code = 200
        get.return_value.json.return_value = {"items": [{"id": CID}]}
        self.assertEqual(yt.api("channels","id",key="sentinel",forHandle="@exemplo"),[{"id":CID}])
        self.assertNotIn("sentinel", str(get.call_args.kwargs["params"]))
        self.assertEqual(get.call_args.kwargs["headers"]["X-Goog-Api-Key"], "sentinel")
        get.return_value.status_code = 403
        get.return_value.json.return_value = {"error":{"errors":[{"reason":"quotaExceeded"}]}}
        with self.assertRaisesRegex(yt.Problem, "Cota"):
            yt.api("channels","id",key="sentinel",id=CID)


class Integration(unittest.TestCase):
    """Isolated schema on a real Postgres. No network calls or production writes."""
    def setUp(self):
        name = sql.Identifier("test_"+uuid.uuid4().hex)
        real_connect = db.connect
        with real_connect() as c:
            c.execute(sql.SQL("CREATE SCHEMA {}").format(name))

        def drop():
            with real_connect() as c:
                c.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(name))
        self.addCleanup(drop)

        def connect():
            conn = real_connect()
            conn.execute(sql.SQL("SET search_path TO {}").format(name))
            return conn

        self.enterContext(patch.object(db, "connect", connect))
        self.enterContext(patch.dict(os.environ, {"YOUTUBE_API_KEY": ""}))
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(yt, "KEY_FILE", Path(folder) / "test.key"))
        self.mock = self.enterContext(patch.object(yt, "api", side_effect=self.source))
        self.at = datetime.now(db.TZ).replace(hour=12, minute=30, second=1, microsecond=0)
        self.enterContext(patch.object(db, "now", lambda: self.at))
        from app.web import app
        app.testing = True
        self.client = app.test_client()
        db.init()
        self.views = 1000
        self.fail = None
        self.hidden = False
        self.recent = True

    def source(self, resource, part, **params):
        if resource == self.fail:
            raise yt.Problem("Falha simulada")
        if resource == "channels":
            return [{"id": CID, "snippet":{"title":"Exemplo","customUrl":"@exemplo"},
                     "statistics":{"viewCount":str(self.views), "videoCount":"40","subscriberCount":"150",
                                   "hiddenSubscriberCount":self.hidden},
                     "contentDetails":{"relatedPlaylists":{"uploads":"UU"+CID[2:]}}}]
        if resource == "playlistItems":
            return [{"contentDetails":{"videoId": VID}}] if self.recent else []
        if resource == "videos":
            return [{"id": VID, "snippet":{"title":"=2+2", "channelId":CID,
                                           "publishedAt":"2026-01-01T10:00:00Z"},
                     "statistics":{"viewCount":str(self.views//2), "likeCount":"34"}}]
        raise AssertionError("Unexpected request")

    def add(self, target="@exemplo", hours=1):
        resp = self.client.post("/api/channels",json=dict(target=target,hours=hours))
        self.assertEqual(resp.status_code, 200, resp.data)
        self.assertEqual(resp.json["id"], CID)

    def dash(self, **query):
        resp = self.client.get("/api/dashboard", query_string=query)
        self.assertEqual(resp.status_code, 200, resp.data)
        return resp.json

    def test_groups_and_usage(self):
        self.add()
        group = self.client.post("/api/groups", json={"name":" Arte "}).json
        self.assertEqual(group["name"], "Arte")
        self.assertEqual(self.client.post("/api/groups", json={"name":"arte"}).status_code, 400)
        self.assertEqual(self.client.patch("/api/channels/"+CID, json={"group_id":group["id"]}).status_code, 200)
        self.assertEqual(self.dash()["channels"][0]["group_id"], group["id"])
        self.assertEqual(self.client.delete("/api/groups/"+str(group["id"]), json={}).status_code, 200)
        self.assertIsNone(self.dash()["channels"][0]["group_id"])
        with db.connect() as conn:
            conn.execute("INSERT INTO youtube_requests VALUES (now()),(now()-interval '25 hours')")
        self.assertEqual(self.dash()["requests24"], 1)

    def test_empty_database_and_key(self):
        self.assertTrue(self.dash()["demo"])
        with db.connect() as c:
            self.assertEqual(c.execute("SELECT count(*) AS n FROM samples").fetchone()["n"], 0)
        key = "z"*38
        self.assertEqual(self.client.post("/api/key", json={"key":key}).status_code,200)
        self.assertFalse(self.dash()["demo"])
        self.assertNotIn(key,str(self.dash()))
        self.assertEqual(yt.KEY_FILE.stat().st_mode & 0o777,0o600)

    def test_collection_persists_every_read(self):
        self.add()
        self.assertFalse(self.dash()["demo"])
        self.assertEqual(self.dash()["latest"]["views"],1000)
        self.assertIsNone(self.dash(video=VID)["latest"]["comments"])
        for delta in (10,60):
            self.at += timedelta(minutes=delta)
            self.views += 50
            self.hidden = True
            self.assertEqual(self.client.post(f"/api/channels/{CID}/collect",json={}).status_code,200)
        self.mock.reset_mock()
        d = self.dash()
        self.assertEqual(d["count"],3)
        self.assertEqual(len(d["series"]),1)
        self.assertEqual(d["latest"]["views"],1100)
        self.assertEqual(d["first"]["views"],1000)
        self.assertIsNone(d["latest"]["subscribers"])
        today = self.at.date()
        self.assertEqual(len(self.dash(start=today.isoformat())["series"]),2)
        self.assertEqual(self.dash(end=(today-timedelta(days=1)).isoformat(),
                                   start=(today-timedelta(days=2)).isoformat())["count"],0)
        for fmt,magic in [("png",b"\x89PNG"),("pdf",b"%PDF"),("xlsx",b"PK")]:
            resp = self.client.get("/api/export/"+fmt)
            self.assertTrue(resp.data.startswith(magic))
        with zipfile.ZipFile(BytesIO(resp.data)) as z:
            for i in (1,2):
                tree = ET.fromstring(z.read(f"xl/worksheets/sheet{i}.xml"))
                self.assertEqual(len(tree.findall(".//{*}sheetData/{*}row")),6)
                self.assertEqual(len(tree.findall(".//{*}f")),0)
        self.mock.assert_not_called()

    def test_scheduling_and_deletion(self):
        self.add(hours=24)
        self.mock.reset_mock()
        worker.tick()
        self.mock.assert_not_called()
        r = self.client.patch("/api/channels/"+CID,json={"hours":2})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.dash()["channels"][0]["hours"],2)
        with db.connect() as c:
            c.execute("UPDATE channels SET next_at=now()-interval '1 minute'")
        self.at += timedelta(hours=2)
        worker.tick()
        self.assertEqual(self.dash()["count"],2)
        self.assertEqual(self.dash()["runs"][0]["origin"],"Automática")
        self.assertEqual(self.client.delete("/api/channels/"+CID,json={}).status_code,200)
        with db.connect() as c:
            for table in ("samples","channels","videos","runs"):
                self.assertFalse(c.execute(f"SELECT * FROM {table}").fetchall())

    def test_pinned_video(self):
        self.recent = False
        self.add(target=VID)
        self.assertTrue(self.dash()["videos"][0]["pinned"])
        self.client.patch("/api/videos/"+VID,json={"channel":CID,"pinned":False})
        self.at += timedelta(hours=1)
        db.collect(channel_id=CID)
        self.assertEqual(self.dash(video=VID)["count"],1)
        self.assertEqual(self.dash()["count"],2)

    def test_errors_and_partial_save(self):
        self.add()
        self.fail = "channels"
        self.at += timedelta(minutes=30)
        db.collect(channel_id=CID)
        self.assertEqual(self.dash()["count"],1)
        self.assertEqual(self.dash()["runs"][0]["error"],"Falha simulada")
        self.fail = "videos"
        self.at += timedelta(minutes=30)
        self.views = 1300
        db.collect(channel_id=CID)
        self.assertEqual(self.dash()["latest"]["views"],1300)
        self.assertEqual(self.dash(video=VID)["count"],1)
        self.assertTrue(self.dash()["runs"][0]["error"])

    def test_retention_and_lock(self):
        self.add()
        with db.connect() as c:
            db.lock(c, CID)
            with self.assertRaises(yt.Problem):
                db.collect(channel_id=CID)
            c.execute("UPDATE samples SET at=now()-interval '29 days'")
            c.execute("UPDATE channels SET last_at=now()-interval '29 days'")
            c.execute("UPDATE videos SET seen=now()-interval '29 days'")
        db.pause_expired_tracking()
        old = self.dash(start="2020-01-01")
        self.assertGreater(old["count"], 0)
        self.assertTrue(old["catalog"])
        self.assertEqual(self.dash()["count"],0)
        self.assertEqual(self.client.get("/api/export/pdf").status_code,400)

    def test_invalid_parameters(self):
        self.assertEqual(self.client.get("/api/dashboard?start=2020-01-01&end=2019-12-31").status_code,400)
        self.assertEqual(self.client.post("/api/channels",json={"target":CID,"hours":0}).status_code,400)
        self.assertEqual(self.client.post("/api/channels",json={},headers={"Origin":"https://example.com"}).status_code,403)
        self.mock.assert_not_called()

    def test_filter_dates_and_snapshot_order(self):
        self.at -= timedelta(days=3)
        self.add()
        self.views = 1050
        self.at += timedelta(days=2)
        db.collect(channel_id=CID)
        self.at += timedelta(days=1)
        self.assertEqual(len(self.dash(days="1")["runs"]),0)
        self.assertEqual([p["views"] for p in self.dash(days="7")["readings"]], [1050,1000])
        self.assertEqual(self.dash(days="1")["prior"][0]["views"],1050)
        for fmt in ("png","pdf","xlsx"):
            self.assertEqual(self.client.get(f"/api/export/{fmt}?days=1").status_code,400)
            self.assertEqual(self.client.get(f"/api/export/{fmt}?days=7&video={VID}&metric=likes").status_code,200)

    def test_later_video_batch_failure(self):
        def partial(channel, pinned):
            yield self.source("videos", "statistics")
            raise yt.Problem("Falha no segundo lote")
        with patch.object(yt, "video_batches", partial):
            self.add()
        self.assertEqual(self.dash()["runs"][0]["count"], 1)
        self.assertIn("segundo lote",self.dash()["runs"][0]["error"])
        self.assertEqual(self.dash(video=VID)["latest"]["views"], 500)

    def test_selection_pause_and_cadence(self):
        self.add()
        def change(paused, cadence):
            r = self.client.patch("/api/videos/"+VID, json=dict(channel=CID,pinned=True,
                                   paused=paused,cadence=cadence))
            self.assertEqual(r.status_code,200)
        change(True,None)
        self.at += timedelta(minutes=1)
        db.collect(channel_id=CID)
        self.assertEqual(self.dash(video=VID)["count"],1)
        change(False,2)
        with db.connect() as c:
            c.execute("UPDATE videos SET due=now()")
        self.at += timedelta(minutes=1)
        db.individual(CID)
        self.assertEqual(self.dash(video=VID)["count"],2)
        change(False,None)
        self.client.patch("/api/channels/"+CID,json={"mode":"selected","recent":12})
        self.at += timedelta(minutes=1)
        db.collect(channel_id=CID)
        self.assertEqual(self.dash(video=VID)["count"],3)

    def test_comments_and_reach(self):
        self.add()
        self.mock.side_effect=None
        self.mock.return_value=[{"snippet":{"topLevelComment":{"id":"abc","snippet":{
             "authorDisplayName":"A","textDisplay":"Olá!","publishedAt":self.at.isoformat()}}}}]
        db.comments()
        self.assertEqual(self.dash(video=VID)["messages"][0]["content"],"Olá!")
        r=self.client.post("/api/videos/"+VID+"/reach",json={"total":100,"searches":30})
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.dash(video=VID)["reach"]["searches"],30)

    def test_playlist_pagination(self):
        self.mock.side_effect=None
        item=lambda i:{"contentDetails":{"videoId":str(i)}}
        self.mock.side_effect=[{"items":[item(1)],"nextPageToken":"next"},{"items":[item(2)]}]
        self.assertEqual(list(yt.uploads("UU")),["1","2"])

    def test_thread_order_and_optional_export(self):
        self.add()
        with db.connect() as c:
            for i,parent in [(2,"root"),(1,"root"),(0,None)]:
                c.execute("INSERT INTO messages VALUES (%s,%s,'Autor',%s,%s,now(),%s)",
                          (str(i) if i else "root", VID, "=mensagem"+str(i),
                           self.at+timedelta(minutes=i),parent))
        self.assertEqual([r["id"] for r in self.dash(video=VID)["messages"]],["root","1","2"])
        def export(fmt, **params):
            response = self.client.get("/api/export/"+fmt,query_string=params)
            self.assertEqual(response.status_code,200)
            return response.data
        with zipfile.ZipFile(BytesIO(export("xlsx"))) as z:
            self.assertNotIn("Comentários",z.read("xl/workbook.xml").decode())
        for video in ("",VID):
            with zipfile.ZipFile(BytesIO(export("xlsx",video=video,comments=1))) as z:
                self.assertIn("Comentários",z.read("xl/workbook.xml").decode())
                self.assertIn(b"=mensagem2",z.read("xl/sharedStrings.xml"))
            self.assertTrue(export("pdf",video=video,comments=1).startswith(b"%PDF"))
        with zipfile.ZipFile(BytesIO(export("png",video=VID,comments=1))) as z:
            self.assertEqual(set(z.namelist()),{"resumo.png","comentarios.xlsx"})

    def test_launch_window(self):
        self.add()
        new_id = "ABC00000000"
        def upcoming(resource, part, **params):
            if resource=="playlistItems":
                return {"items":[{"contentDetails":{"videoId":new_id,"videoPublishedAt":self.at.isoformat()}}]}
            result=self.source(resource,part,**params)
            if resource=="videos":
                result[0]["id"]=new_id
                result[0]["snippet"]["publishedAt"]=self.at.isoformat()
            return result
        self.mock.side_effect=upcoming
        self.at=datetime.now(db.TZ)
        self.client.patch("/api/channels/"+CID,json={"launch_days":1})
        db.discover(CID)
        v=next(x for x in self.dash()["catalog"] if x["id"]==new_id)
        self.assertEqual(v["cadence"],1)
        self.assertEqual(datetime.fromisoformat(v["auto_until"]),self.at+timedelta(days=1))
        with db.connect() as c:
            c.execute("UPDATE videos SET auto_until=now() WHERE id=%s",(new_id,))
        db.pause_expired_tracking()
        self.assertTrue(next(x for x in self.dash()["catalog"] if x["id"]==new_id)["paused"])

    def test_thumbnail_counts_and_comparison(self):
        from app import thumbnails
        from PIL import Image
        self.add()
        for color in ("red","blue","red"):
            with db.connect() as c:
                row=c.execute("""UPDATE videos SET image='https://i.ytimg.com/test.jpg',
                       thumb_due=now() RETURNING id,image,thumb_due""").fetchone()
            buf=BytesIO()
            Image.new("RGB",(320,180),color).save(buf,"PNG")
            with patch("app.thumbnails.requests.get") as get:
                response=get.return_value.__enter__.return_value
                response.status_code=200
                response.raw.read.return_value=buf.getvalue()
                thumbnails.observe(row)
        self.assertEqual([x["hits"] for x in self.dash(video=VID)["variants"]],[2,1])
        with db.connect() as c:
            db.save_videos(c,CID,[{"id":"second","snippet":{"title":"Outro"},
                           "statistics":{"viewCount":"50"}}],set())
        for fmt, magic in (("xlsx",b"PK"),("pdf",b"%PDF"),("png",b"\x89PNG")):
            response=self.client.get(f"/api/compare/{fmt}?id={VID}&id=second")
            self.assertEqual(response.status_code,200)
            self.assertTrue(response.data.startswith(magic))
        self.assertEqual(self.client.get(f"/api/compare/pdf?id={VID}&id={VID}").status_code,400)

    def test_live_commit(self):
        self.add()
        with db.connect() as listener:
            listener.execute('LISTEN channelfy_events')
            listener.commit()
            self.at += timedelta(minutes=1)
            db.collect(channel_id=CID)
            events = list(listener.notifies(timeout=2,stop_after=1))
            self.assertTrue(any(e.payload=="channel:"+CID for e in events))
            self.assertEqual(self.dash()["count"],2)

    def test_home_summary(self):
        self.add()
        self.at += timedelta(minutes=1)
        self.views += 123
        db.collect(channel_id=CID)
        channel = self.dash(home="1")["channels"][0]
        self.assertEqual(channel["summary"]["views"], self.views)
        self.assertEqual(channel["trend"], [self.views-123, self.views])
        self.assertEqual(channel["summary"]["uploads"], 40)

    def test_request_notification(self):
        with db.connect() as listener:
            listener.execute("LISTEN channelfy_events")
            listener.commit()
            with db.connect() as writer:
                writer.execute("INSERT INTO youtube_requests DEFAULT VALUES")
            events = list(listener.notifies(timeout=2, stop_after=1))
            self.assertIn("request", [event.payload for event in events])
