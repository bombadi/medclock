"""Config-only backup retention, safe restoration, API and web guards."""
import io
import ipaddress
import json
import os
import re
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import patch

import medclock_backup_store as local
from medclock_backup import API, Worker
from medclock_store import Store
from medclock_tones import DEFAULT_TONE, DEFAULT_VOLUME
from monitor import app, backups

TOKEN="a"*64
NOW=1798556400


class FakeAPI:
    """Exercises the actual server persistence, without network sockets."""
    def __init__(self,path):
        self.path=path
        self.fail=False
    def catalog(self):
        if self.fail:
            raise OSError("offline")
        with app.database(self.path) as db:
            return backups.metadata(db,app.DEVICE)
    def upload(self,row):
        if self.fail:
            raise OSError("offline")
        with app.database(self.path) as db:
            return backups.put(db,{"device_id":app.DEVICE,"backup_id":row["backup_id"],
                "created_at":row["created"],"kind":row["kind"],"config":json.loads(row["config"])},NOW,app.DEVICE)["backups"]
    def download(self,identifier):
        if self.fail:
            raise OSError("offline")
        with app.database(self.path) as db:
            result=backups.get(db,app.DEVICE,identifier)
        if result is None:
            raise urllib.error.HTTPError("https://example.invalid",404,"missing",{},None)
        return local.validate_config(result["config"])


class BackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory=Path(self.tmp.name)
        self.store=Store(self.directory/"pi")
        self.server=self.directory/"server.sqlite3"
        app.initialize(self.server)
        self.api=FakeAPI(self.server)
        self.worker=Worker(self.store,self.api)

    def queue(self):
        with self.store.connection() as db:
            return [dict(r) for r in db.execute("SELECT * FROM backup_queue ORDER BY seq")]

    def flush(self):
        self.worker.step()
        while self.queue():
            self.worker.step()

    def test_initial_seed_and_config_changes(self):
        self.flush()
        self.assertEqual(len(self.api.catalog()),1)
        self.assertEqual(self.api.catalog()[0]["kind"],"initial")
        self.store.save_audio_settings(DEFAULT_TONE,DEFAULT_VOLUME)
        self.assertEqual(self.queue(),[])
        self.store.save("Test medication","08:00",now=NOW-86400)
        self.assertEqual(len(self.queue()),1)
        reminder=self.store.reminders()[0]
        self.store.save("Test medication","08:00",reminder_id=reminder["id"],now=NOW)
        self.assertEqual(len(self.queue()),1)
        self.assertEqual(self.store.reminders()[0]["effective_from"],NOW-86400)
        self.store.adjust_volume(10)
        config=json.loads(self.queue()[-1]["config"])
        self.assertEqual(set(config),{"schema","tone","volume","reminders"})
        self.assertEqual(config["reminders"],[{"name":"Test medication","hhmm":"08:00","enabled":1}])
        self.assertEqual(config["volume"],DEFAULT_VOLUME+10)
        self.assertNotIn("effective_from",str(config))
        self.store.scan(NOW)
        self.assertEqual(len(self.queue()),2)
        self.flush()
        self.assertEqual(len(self.api.catalog()),3)
        self.assertFalse(self.queue())

    def test_offline_last_five_retry_and_idempotent_server(self):
        self.api.fail=True
        self.store.save("Private name","08:00",now=NOW)
        for n in range(7):
            self.store.save_audio_settings(DEFAULT_TONE,20+n)
        pending=self.queue()
        self.assertEqual(len(pending),5)
        with self.assertRaises(OSError):
            self.worker.step()
        self.assertEqual(self.queue(),pending)
        self.api.fail=False
        self.flush()
        catalog=self.api.catalog()
        self.assertEqual([r["backup_id"] for r in catalog], [r["backup_id"] for r in reversed(pending)])
        first=self.api.upload(pending[-1])
        self.assertEqual(first,catalog)
        self.store.save_audio_settings(DEFAULT_TONE,95)
        self.flush()
        self.assertEqual(len(self.api.catalog()),5)
        self.assertNotIn(pending[0]["backup_id"],[r["backup_id"] for r in self.api.catalog()])

    def test_restore_preview_preserves_occurrences_and_monitor_state(self):
        self.store.save("Original","08:00",now=NOW-86400)
        self.store.save_audio_settings(DEFAULT_TONE,30)
        self.flush()
        target=self.api.catalog()[0]["backup_id"]
        self.store.save("New","09:00",now=NOW-86400)
        self.store.save_audio_settings(DEFAULT_TONE,70)
        self.flush()
        from medclock_monitor import snapshot
        snapshot(self.store,True,True,NOW)
        self.store.scan(NOW)
        with self.store.connection() as db:
            # Capture existing occurrences and a real confirmation, even if
            # its scheduled time differs from NOW.
            row=db.execute("SELECT id FROM occurrences ORDER BY scheduled_at DESC LIMIT 1").fetchone()
            if row:
                db.execute("UPDATE occurrences SET status='confirmed',resolved_at=? WHERE id=?",(NOW,row[0]))
            protected={t:[tuple(r) for r in db.execute("SELECT * FROM "+t)] for t in
                       ("occurrences","monitor_state","monitor_outbox","scheduler_state")}
            baseline=local.read_config(db)
        local.request_restore(self.store,target)
        self.worker.step()
        preview=local.view(self.store)["restore"]
        self.assertEqual(preview["state"],"ready")
        self.assertEqual(preview["config"]["volume"],30)
        self.assertEqual(self.store.audio_settings()[1],70)
        self.assertEqual(len(self.store.reminders()),2)
        local.apply_restore(self.store,preview["request_id"],now=NOW+5)
        self.assertEqual(self.store.audio_settings()[1],30)
        self.assertEqual([r["name"] for r in self.store.reminders()],["Original"])
        with self.store.connection() as db:
            for t,rows in protected.items():
                self.assertEqual([tuple(r) for r in db.execute("SELECT * FROM "+t)],rows)
            self.assertEqual(db.execute("SELECT effective_from FROM reminders").fetchone()[0],NOW-86400)
        self.assertEqual(self.queue()[-1]["kind"],"restore")
        self.assertIsNone(local.view(self.store)["restore"])
        self.flush()
        self.assertEqual(self.api.catalog()[0]["kind"],"restore")

    def test_restore_new_card_does_not_upload_default_before_restore(self):
        self.store.save("Backup plan","08:00",now=NOW)
        self.flush()
        target=self.api.catalog()[0]["backup_id"]
        fresh=Store(self.directory/"fresh")
        worker=Worker(fresh,self.api)
        worker.step()
        self.assertEqual(fresh.reminders(),[])
        self.assertEqual(self.api.catalog()[0]["backup_id"],target)
        self.assertEqual(local.view(fresh)["pending"],0)
        local.request_restore(fresh,target)
        worker.step()
        local.apply_restore(fresh,local.view(fresh)["restore"]["request_id"],now=NOW+10)
        self.assertEqual(fresh.reminders()[0]["effective_from"],NOW+10)

    def test_stale_preview_cancel_and_expired_version(self):
        self.store.save("Home","08:00",now=NOW)
        self.flush()
        identifier=self.api.catalog()[0]["backup_id"]
        local.request_restore(self.store,identifier)
        self.worker.step()
        preview=local.view(self.store)["restore"]
        self.store.adjust_volume(10)
        with self.assertRaises(ValueError):
            local.apply_restore(self.store,preview["request_id"])
        local.cancel_restore(self.store,preview["request_id"])
        self.assertIsNone(local.view(self.store)["restore"])
        local.request_restore(self.store,identifier)
        with app.database(self.server) as db:
            db.execute("DELETE FROM config_backups WHERE backup_id=?",(identifier,))
        self.worker.step()
        self.assertEqual(local.view(self.store)["restore"]["state"],"error")
        self.assertEqual(self.store.audio_settings()[1],DEFAULT_VOLUME+10)

    def test_payload_validation_and_api_authorization(self):
        self.store.save("Private medication","17:00",now=NOW)
        row=self.queue()[0]
        payload={"device_id":app.DEVICE,"backup_id":row["backup_id"],"created_at":NOW,"kind":"plan","config":json.loads(row["config"])}
        def request(path,method="GET",token=TOKEN,body=None):
            raw=json.dumps(body if body is not None else {}).encode()
            codes=[]
            result=app.application({"PATH_INFO":path,"REQUEST_METHOD":method,
                "HTTP_AUTHORIZATION":"Bearer "+token,"CONTENT_LENGTH":str(len(raw)),"wsgi.input":io.BytesIO(raw)},
                lambda code,headers:codes.append(code))
            return codes[0],json.loads(b"".join(result))
        with patch.object(app,"PATH",self.server),patch.dict(os.environ,{"MEDCLOCK_API_TOKEN":TOKEN,"MONITOR_ADMIN_TOKEN":"b"*64}):
            self.assertEqual(request("/api/v1/backups",token="bad")[0],"401 Unauthorized")
            self.assertEqual(request("/api/v1/backups","POST",token="bad",body=payload)[0],"401 Unauthorized")
            self.assertEqual(request("/api/v1/backups","POST",body=payload|{"device_id":"other"})[0],"400 Bad Request")
            self.assertEqual(request("/api/v1/backups","POST",body=payload|{"config":payload["config"]|{"occurrences":[]}})[0],"400 Bad Request")
            code,response=request("/api/v1/backups","POST",body=payload)
            self.assertEqual(code,"200 OK")
            self.assertEqual(response["ack"],row["backup_id"])
            self.assertNotIn("Private medication",str(response))
            self.assertNotIn("Private medication",str(request("/api/v1/backups")))
            path="/api/v1/backups/"+row["backup_id"]
            self.assertEqual(request(path,token="bad")[0],"401 Unauthorized")
            self.assertEqual(request(path,token="b"*64)[0],"401 Unauthorized")
            self.assertIn("Private medication",str(request(path)))
            self.assertEqual(request(path,"POST",body=payload)[0],"404 Not Found")
            self.assertEqual(request("/api/v1/backups/"+"0"*32)[0],"404 Not Found")
            conflict=payload|{"config":payload["config"]|{"volume":99}}
            self.assertEqual(request("/api/v1/backups","POST",body=conflict)[0],"400 Bad Request")
        with self.assertRaises(ValueError):
            API("http://example.invalid/api/v1/sync",TOKEN,app.DEVICE)

    def test_restore_requires_local_confirmation_and_csrf(self):
        try:
            from medclock_web import create_app
        except ModuleNotFoundError as exc:
            if exc.name=="flask":
                self.skipTest("Flask only installed on target")
            raise
        self.store.save("Old plan","08:00",now=NOW)
        self.flush()
        target=self.api.catalog()[0]["backup_id"]
        appweb=create_app(self.store,"192.168.4.67",ipaddress.ip_network("192.168.4.0/24"))
        client=appweb.test_client()
        opts={"base_url":"http://192.168.4.67","environ_overrides":{"REMOTE_ADDR":"192.168.4.99"}}
        with patch("medclock_web.current_time_confirmed",return_value=True):
            page=client.get("/system",**opts)
            csrf=re.search(rb'name="csrf" value="([^"]+)"',page.data).group(1).decode()
            self.assertEqual(client.post("/system/backup",data={"op":"preview","backup_id":target},**opts).status_code,403)
            client.post("/system/backup",data={"op":"preview","backup_id":target,"csrf":csrf},**opts)
            self.worker.step()
            preview=local.view(self.store)["restore"]
            self.assertIn(b"Old plan",client.get("/system",**opts).data)
            data={"op":"apply","request_id":preview["request_id"],"csrf":csrf}
            client.post("/system/backup",data=data,**opts)
            self.assertEqual(local.view(self.store)["restore"]["state"],"ready")
            client.post("/system/backup",data=data|{"confirm":"on"},**opts)
            self.assertIsNone(local.view(self.store)["restore"])


if __name__=="__main__":
    unittest.main()
