"""Dashboard authentication, monitoring semantics and read-only HTML tests."""
import base64
import io
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from monitor import app, dashboard
from medclock_monitor import snapshot
from medclock_store import Store, ZONE


class DashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "monitor.sqlite3"
        app.initialize(self.path)
        self.now = datetime(2026, 12, 29, 12, 30, tzinfo=ZONE).timestamp()
        self.patches = [
            patch.object(app, "PATH", self.path),
            patch.object(app.time, "time", return_value=self.now),
            patch.dict(os.environ, {"MONITOR_DASHBOARD_USER": "medclock",
                "MONITOR_DASHBOARD_PASSWORD": "a-dashboard-secret-0001",
                "MEDCLOCK_API_TOKEN": "a"*64, "MONITOR_ADMIN_TOKEN": "b"*64,
                "PUSHOVER_APP_TOKEN": "", "PUSHOVER_USER_KEY": ""}),
        ]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.auth = "Basic " + base64.b64encode(b"medclock:a-dashboard-secret-0001").decode()

    def request(self, auth="", query="", method="GET", path="/"):
        output = []
        result = app.application(
            {"PATH_INFO": path, "QUERY_STRING": query, "REQUEST_METHOD": method,
             "HTTP_AUTHORIZATION": auth, "wsgi.input": io.BytesIO(), "CONTENT_LENGTH": "0"},
            lambda status, headers: output.append((status,dict(headers))))
        return (*output[0],b"".join(result).decode())

    def sample(self):
        """Pi's actual snapshot shape with two independent reminder groups."""
        local = Store(Path(self.tmp.name)/"pi")
        local.save("TOP SECRET MEDICATION", "08:00", now=self.now-86400)
        local.save("SECOND PRIVATE NAME", "12:00", now=self.now-86400)
        local.save("FUTURE PRIVATE NAME", "20:00", now=self.now-86400)
        eight = datetime(2026,12,29,8,0,tzinfo=ZONE).timestamp()
        alarm = local.scan(eight)[0]
        local.resolve(alarm.id, "confirm", eight+60)
        local.scan(self.now)
        report = snapshot(local,True,True,self.now)
        report["device_id"] = app.DEVICE
        app.sync(report,self.now,self.path)
        app.evaluate(self.now,self.path)

    def model(self, query="", now=None):
        with app.database(self.path) as db:
            return dashboard.read_model(db,self.now if now is None else now,query)

    def test_auth_fail_closed_and_no_database_touch(self):
        with patch.object(app,"database",side_effect=AssertionError("auth before read")):
            status,headers,body = self.request()
            self.assertEqual(status,"401 Unauthorized")
            self.assertIn("Basic",headers["WWW-Authenticate"])
            self.assertNotIn("MedClock online",body)
            self.assertEqual(self.request("Basic garbled!")[0],"401 Unauthorized")
            self.assertEqual(self.request("Bearer "+"b"*64)[0],"401 Unauthorized")
            with patch.dict(os.environ,{"MONITOR_DASHBOARD_PASSWORD":""}):
                self.assertEqual(self.request(self.auth)[0],"503 Service Unavailable")
            with patch.dict(os.environ,{"MONITOR_DASHBOARD_PASSWORD":"b"*64}):
                self.assertEqual(self.request(self.auth)[0],"503 Service Unavailable")

    def test_auth_headers_route_and_no_data(self):
        status,headers,body = self.request(self.auth)
        self.assertEqual(status,"200 OK")
        self.assertIn("no-store",headers["Cache-Control"])
        self.assertEqual(headers["X-Frame-Options"],"DENY")
        self.assertIn("frame-ancestors 'none'",headers["Content-Security-Policy"])
        self.assertIn("Warte auf MedClock",body)
        self.assertNotIn("a-dashboard-secret-0001",body)
        self.assertNotIn("a"*64,body)
        self.assertEqual(self.request(self.auth,method="HEAD")[2],"")
        self.assertEqual(self.request(self.auth,method="POST")[0],"404 Not Found")
        self.assertEqual(self.request(self.auth,path="/api/v1/status")[0],"401 Unauthorized")
        self.assertEqual(self.request(path="/healthz")[0],"200 OK")

    def test_calendar_and_planned_status_no_names(self):
        self.sample()
        model = self.model()
        rows = model["today_rows"]
        self.assertEqual([(r["hhmm"],r["status"]) for r in rows],
                         [("08:00","confirmed"),("12:00","missed"),("20:00","planned")])
        self.assertEqual(dashboard.calendar_state(rows),"missed")
        status,headers,body = self.request(self.auth)
        self.assertEqual(status,"200 OK")
        for secret in ("TOP SECRET MEDICATION","SECOND PRIVATE NAME","FUTURE PRIVATE NAME"):
            self.assertNotIn(secret,body)
        self.assertIn("MedClock online",body)
        self.assertIn("1 / 3",body)
        self.assertIn("Dezember 2026",body)
        self.assertIn("Verpasst",body)
        self.assertIn("Geplant",body)
        self.assertIn('http-equiv="refresh"',body)

    def test_past_no_project_and_queries_safe(self):
        self.sample()
        model = self.model("month=2026-11&day=2026-11-15")
        self.assertEqual(model["selected"].isoformat(),"2026-11-15")
        self.assertEqual(model["selected_rows"],[])
        self.assertEqual(len(model["today_rows"]),3)
        html = self.request(self.auth,query="month=2026-11&day=2026-11-15")[2]
        self.assertNotIn('http-equiv="refresh"',html)
        self.assertIn("November 2026",html)
        self.assertIn("Keine Daten für diesen Tag",html)
        self.assertEqual(self.model("month=9999-99&day=x")["selected"].isoformat(),"2026-12-29")
        self.assertEqual(self.model("month=2027-01")["month"].isoformat(),"2026-12-01")
        self.assertEqual(self.model("month=2026-12&day=2026-12-30")["selected"].isoformat(),"2026-12-29")

    def test_offline_unknown_and_event_escape(self):
        self.sample()
        with app.database(self.path) as db:
            db.execute("UPDATE heartbeat SET seen=?", (self.now-301,))
            db.execute("DELETE FROM groups WHERE day=? AND hhmm='12:00'",("2026-12-29",))
            db.execute("INSERT INTO notices(created,message) VALUES(?,?)",(self.now,"<script>alert(1)</script>"))
        model = self.model()
        self.assertEqual(model["today_rows"][1]["status"],"unknown")
        self.assertEqual(dashboard.calendar_state(model["today_rows"]),"open")
        body = self.request(self.auth)[2]
        self.assertIn("MedClock offline",body)
        self.assertIn("Status ausstehend",body)
        self.assertIn("Datenstand ist möglicherweise unvollständig",body)
        self.assertNotIn("<script>alert(1)</script>",body)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;",body)

    def test_color_priority(self):
        rows = lambda *statuses: [{"status":s,"confirmed_late":0} for s in statuses]
        self.assertEqual(dashboard.calendar_state(rows()),"empty")
        self.assertEqual(dashboard.calendar_state(rows("confirmed")),"good")
        self.assertEqual(dashboard.calendar_state(rows("confirmed","planned")),"open")
        self.assertEqual(dashboard.calendar_state([{"status":"confirmed","confirmed_late":1}]),"late")
        self.assertEqual(dashboard.calendar_state(rows("missed","pending")),"missed")

    def test_backup_metadata_never_displays_config(self):
        from monitor import backups
        payload={"device_id": app.DEVICE,"backup_id":"a"*32,"created_at":self.now,
                 "kind":"plan","config":{"schema":1,"reminders":[{"name":"Private backup medication","hhmm":"08:00","enabled":1}],
                                        "tone":"01-sanfter-gong","volume":35}}
        with app.database(self.path) as db:
            backups.put(db,payload,self.now,app.DEVICE)
        status,_,body=self.request(self.auth)
        self.assertEqual(status,"200 OK")
        self.assertIn("Konfigurations-Backups",body)
        self.assertIn("Medikamentenplan",body)
        self.assertNotIn("Private backup medication",body)
        self.assertNotIn("a"*32,body)

    def test_dashboard_does_not_mutate_database(self):
        self.sample()
        with app.database(self.path) as db:
            old = list(db.iterdump())
        for query in ("","month=2026-11","month=2026-12&day=2026-12-29"):
            self.assertEqual(self.request(self.auth,query=query)[0],"200 OK")
        with app.database(self.path) as db:
            self.assertEqual(list(db.iterdump()),old)


if __name__ == "__main__":
    unittest.main()
