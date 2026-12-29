"""Optional independent VPS backup sender and local restore preview loader."""
import json
import math
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request

import medclock_backup_store as local
from medclock_monitor import NoRedirect
from medclock_store import Store

MAX_RESPONSE=256*1024


class API:
    def __init__(self, url, token, device):
        parsed=urllib.parse.urlsplit(url)
        if (parsed.scheme!="https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.query or parsed.fragment or parsed.path!="/api/v1/sync"):
            raise ValueError("Ungültige Monitor-URL.")
        if not isinstance(token,str) or len(token)<32:
            raise ValueError("Ungültiger API-Token.")
        self.base=urllib.parse.urlunsplit((parsed.scheme,parsed.netloc,"/api/v1/backups","",""))
        self.token=token
        self.device=device

    def call(self, suffix="", payload=None):
        encoded=None if payload is None else json.dumps(payload,ensure_ascii=False,allow_nan=False).encode()
        if encoded is not None and len(encoded)>MAX_RESPONSE:
            raise ValueError("Backup zu gross.")
        req=urllib.request.Request(self.base+suffix,data=encoded,headers={
            "Authorization":"Bearer "+self.token, "Content-Type":"application/json",
            "Accept":"application/json"},method="GET" if payload is None else "POST")
        with urllib.request.build_opener(NoRedirect()).open(req,timeout=8) as response:
            raw=response.read(MAX_RESPONSE+1)
        if len(raw)>MAX_RESPONSE:
            raise ValueError("Zu grosse Serverantwort.")
        return json.loads(raw)

    def catalog(self):
        return validate_catalog(self.call()["backups"])

    def upload(self,row):
        config=local.validate_config(json.loads(row["config"]))
        response=self.call(payload={"device_id":self.device,"backup_id":row["backup_id"],
                                   "created_at":row["created"],"kind":row["kind"],"config":config})
        if response["ack"]!=row["backup_id"]:
            raise ValueError("Ungültige Backup-Bestätigung.")
        return validate_catalog(response["backups"])

    def download(self,identifier):
        if not local.HEX_ID.fullmatch(identifier):
            raise ValueError("Ungültige Backup-ID.")
        result=self.call("/"+identifier)
        if type(result) is not dict or result.get("backup_id")!=identifier:
            raise ValueError("Ungültige Backup-Antwort.")
        validate_catalog([{k:v for k,v in result.items() if k!="config"}])
        return local.validate_config(result["config"])


def validate_catalog(rows):
    if type(rows) is not list or len(rows)>local.RETAIN:
        raise ValueError("Ungültige Backup-Liste.")
    ids=set()
    for row in rows:
        if type(row) is not dict or set(row)!={"backup_id","created_at","received_at","kind"}:
            raise ValueError("Ungültige Backup-Metadaten.")
        if type(row["backup_id"]) is not str or not local.HEX_ID.fullmatch(row["backup_id"]) or row["backup_id"] in ids:
            raise ValueError("Ungültige Backup-ID.")
        if row["kind"] not in local.KINDS:
            raise ValueError("Ungültige Backup-Art.")
        if any(type(row[k]) not in (int,float) or not math.isfinite(row[k]) or not 0<=row[k]<4102444800
               for k in ("created_at","received_at")):
            raise ValueError("Ungültiges Backup-Datum.")
        ids.add(row["backup_id"])
    return rows


class Worker:
    def __init__(self, store, api):
        self.store=store
        self.api=api
        self.next_catalog=0

    def set_status(self,status):
        with self.store.connection() as db:
            db.execute("UPDATE backup_state SET status=? WHERE id=1 AND status!=?",(status,status))

    def catalog(self,rows):
        with self.store.connection() as db:
            db.execute("UPDATE backup_state SET catalog=?,catalog_at=?,status='online' WHERE id=1",
                       (json.dumps(rows,separators=(",",":")),time.time()))
        self.next_catalog=time.monotonic()+60

    def step(self):
        # Read-only VPS access on start; never upload default settings over an
        # existing fresh-install recovery history. Network does not hold a DB lock.
        if time.monotonic()>=self.next_catalog:
            rows=self.api.catalog()
            local.seed(self.store,rows)
            self.catalog(rows)
        with self.store.connection() as db:
            requested=db.execute("SELECT * FROM backup_restore WHERE id=1 AND state='requested'").fetchone()
            pending=db.execute("SELECT * FROM backup_queue ORDER BY seq LIMIT 1").fetchone()
        # Prepare before sending pending snapshots, so retention cannot
        # retire the selected version in the middle of a restore request.
        if requested:
            nonce=requested["request_id"]
            try:
                config=self.api.download(requested["backup_id"])
            except urllib.error.HTTPError as exc:
                if exc.code!=404:
                    raise
                self.restore_error(nonce,"Diese Backup-Version ist nicht mehr auf dem VPS vorhanden.")
            except (ValueError,KeyError,TypeError):
                self.restore_error(nonce,"Backup ungültig oder inkompatibel. Einstellungen unverändert.")
            else:
                with self.store.connection() as db:
                    db.execute("""UPDATE backup_restore SET state='ready',config=?,message=''
                                  WHERE id=1 AND request_id=? AND state='requested'""",
                               (local.canonical(config),nonce))
        if pending:
            rows=self.api.upload(dict(pending))
            with self.store.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("DELETE FROM backup_queue WHERE backup_id=?",(pending["backup_id"],))
                db.execute("UPDATE backup_state SET catalog=?,catalog_at=?,status='online' WHERE id=1",
                           (json.dumps(rows,separators=(",",":")),time.time()))
            self.next_catalog=time.monotonic()+60

    def restore_error(self,nonce,message):
        with self.store.connection() as db:
            db.execute("UPDATE backup_restore SET state='error',message=?,config=NULL WHERE id=1 AND request_id=? AND state='requested'",
                       (message,nonce))


def main():
    api=API(os.environ["MEDCLOCK_MONITOR_URL"],os.environ["MEDCLOCK_API_TOKEN"],
            os.environ.get("MEDCLOCK_DEVICE_ID","medclock-01"))
    worker=Worker(Store(),api)
    retry=5
    while True:
        try:
            worker.step()
            retry=5
        except (OSError,sqlite3.Error,ValueError,KeyError,TypeError) as exc:
            # Exception text could include payload or credentials.
            print("Backup: Übertragung fehlgeschlagen ("+type(exc).__name__+")",flush=True)
            try:
                worker.set_status("error")
            except sqlite3.Error:
                pass
            worker.next_catalog=0
            retry=min(60,retry*2)
        time.sleep(retry)


if __name__=="__main__":
    main()
