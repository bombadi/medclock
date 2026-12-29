"""Monitor tests without network, GPIO, Docker or Pushover credentials."""
import io
import json
import os
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from medclock_store import Store, ZONE
from medclock_monitor import snapshot, acknowledge
from monitor import app


class MonitorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.local = Store(Path(self.tmp.name)/"pi")
        self.path = Path(self.tmp.name)/"monitor.sqlite3"
        app.initialize(self.path)
        self.now = datetime(2026,12,29,8,0,tzinfo=ZONE).timestamp()
        self.local.save("Very private medication", "08:00", now=self.now-3600)

    def report(self, now, healthy=True, clock=True):
        payload = snapshot(self.local,clock,healthy,now)
        payload["device_id"] = app.DEVICE
        return payload

    def send(self, now, healthy=True):
        report = self.report(now,healthy)
        ack = app.sync(report,now,self.path)
        acknowledge(self.local,report["events"],ack)
        return report

    def notices(self):
        with app.database(self.path) as db:
            return [r["message"] for r in db.execute("SELECT * FROM notices ORDER BY id")]

    def test_outbox_bootstrap_and_dedup(self):
        alarm = self.local.scan(self.now)[0]
        with self.local.connection() as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM monitor_outbox").fetchone()[0],0)
        payload = self.report(self.now)
        self.assertNotIn("Very private",json.dumps(payload))
        self.assertEqual(len(payload["events"]),1)
        self.assertEqual(app.sync(payload,self.now,self.path),app.sync(payload,self.now,self.path))
        self.local.resolve(alarm.id,"confirm",self.now+20)
        with self.assertRaises(ValueError):
            acknowledge(self.local,payload["events"],[])
        acknowledge(self.local,payload["events"],[payload["events"][0]["seq"]])
        new = self.send(self.now+20)
        self.assertEqual(new["events"][0]["status"],"confirmed")
        app.sync(payload,self.now+20,self.path)
        with app.database(self.path) as db:
            self.assertEqual(db.execute("SELECT status FROM groups").fetchone()[0],"confirmed")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM received").fetchone()[0],2)

    def test_missing_confirmation_and_recovery(self):
        self.local.scan(self.now)
        self.send(self.now)
        due = self.now+1021
        self.local.scan(due)
        self.send(due)
        app.evaluate(due,self.path)
        self.assertEqual(self.notices(),[])
        due += 120
        app.evaluate(due,self.path)
        app.evaluate(due+1,self.path)
        self.assertEqual(len(self.notices()),1)
        self.assertIn("keine Bestätigung",self.notices()[0])
        alarm = self.local.missed_alarm("2026-12-29")
        self.local.resolve(alarm.id,"confirm_missed",due+30)
        self.local.scan(due+30)
        self.send(due+30)
        app.evaluate(due+30,self.path)
        self.assertEqual(len(self.notices()),2)
        self.assertIn("nachträglich bestätigt",self.notices()[1])

    def test_offline_and_recovery_no_missing_while_unknown(self):
        self.local.scan(self.now)
        self.send(self.now)
        app.evaluate(self.now+1021,self.path)
        app.evaluate(self.now+1030,self.path)
        self.assertEqual(len(self.notices()),1)
        self.assertIn("nicht erreichbar",self.notices()[0])
        self.local.scan(self.now+1031)
        self.send(self.now+1031,healthy=False)
        app.evaluate(self.now+1031,self.path)
        self.assertEqual(len(self.notices()),2)
        self.assertIn("online",self.notices()[1])

    def test_snooze_and_clock_invalid(self):
        self.report(self.now-20,clock=False)
        alarm=self.local.scan(self.now)[0]
        self.local.resolve(alarm.id,"snooze",self.now+200)
        self.local.scan(self.now+200)
        self.send(self.now+200)
        self.local.scan(self.now+1021)
        self.send(self.now+1021)
        app.evaluate(self.now+1021,self.path)
        self.assertEqual(self.notices(),[])
        payload = self.report(self.now+1022,clock=False)
        self.assertIsNone(payload["schedule"])
        self.assertEqual(payload["events"],[])
        app.sync(payload,self.now+1022,self.path)
        app.evaluate(self.now+1143,self.path)
        self.assertIn("System- oder Zeitfehler",self.notices()[0])

    def test_backlog_suppresses_missing(self):
        due=self.now+2000
        self.local.scan(due)
        payload=self.report(due)
        payload["queue_remaining"]=1
        app.sync(payload,due,self.path)
        app.evaluate(due,self.path)
        self.assertEqual(self.notices(),[])

    def test_validation_and_http_auth(self):
        payload=self.report(self.now)
        payload["medication"]="private"
        with self.assertRaises(ValueError):
            app.sync(payload,self.now,self.path)
        token="a"*64
        with patch.object(app,"PATH",self.path), patch.dict(os.environ,{"MEDCLOCK_API_TOKEN":token,"MONITOR_ADMIN_TOKEN":"b"*64}):
            def request(path,auth=None,body=None):
                code=[]
                raw=json.dumps(body or {}).encode()
                response=app.application({"PATH_INFO":path,"REQUEST_METHOD":"POST" if body else "GET",
                    "HTTP_AUTHORIZATION":auth or "", "CONTENT_LENGTH":str(len(raw)), "wsgi.input":io.BytesIO(raw)},lambda c,h:code.append(c))
                return code[0],json.loads(b"".join(response))
            self.assertEqual(request("/healthz")[0],"200 OK")
            self.assertEqual(request("/api/v1/status")[0],"401 Unauthorized")
            self.assertEqual(request("/api/v1/status","Bearer "+"b"*64)[0],"200 OK")
            self.assertEqual(request("/api/v1/sync",body=payload)[0],"401 Unauthorized")
            self.assertEqual(request("/api/v1/sync","Bearer "+token,payload)[0],"400 Bad Request")
            valid=self.report(self.now)
            with patch.object(app.time,"time",return_value=self.now):
                self.assertEqual(request("/api/v1/sync","Bearer "+token,valid)[0],"200 OK")

    def test_push_retry(self):
        self.local.scan(self.now)
        self.send(self.now)
        app.evaluate(self.now+301,self.path)
        calls=[]
        def fail(msg):
            raise OSError("not available")
        app.deliver(self.now+301,self.path,fail)
        app.deliver(self.now+302,self.path,calls.append)
        self.assertEqual(calls,[])
        app.deliver(self.now+362,self.path,calls.append)
        app.deliver(self.now+363,self.path,calls.append)
        self.assertEqual(len(calls),1)


if __name__=="__main__":
    unittest.main()
