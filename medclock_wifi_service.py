#!/usr/bin/python3
"""Privileged, narrowly scoped NetworkManager broker; installed root-owned.

Protocol: one bounded JSON request per local Unix socket. The systemd-owned
socket is accessible only to the MedClock account. No arbitrary commands,
passwords in argv, shell, credential output, or alarm database access.
"""
import ipaddress
import json
import os
import pwd
import queue
import re
import socket
import socketserver
import struct
import subprocess
import sys
import threading
import time
import uuid

IFACE = "wlan0"
BUS = "org.freedesktop.NetworkManager"
NM_PATH = "/org/freedesktop/NetworkManager"
SETTINGS = BUS + ".Settings"
CONNECTION = SETTINGS + ".Connection"
DEVICE = BUS + ".Device"
WIRELESS = DEVICE + ".Wireless"
ACTIVE = BUS + ".Connection.Active"
AP = BUS + ".AccessPoint"
PROPS = "org.freedesktop.DBus.Properties"
WIFI_TYPE = "802-11-wireless"
SEC = WIFI_TYPE + "-security"
MAX_REQUEST = 4096


class WifiError(Exception):
    """User-safe error; never contain raw NetworkManager diagnostics."""


def validate_ssid(value):
    if type(value) is not str or not 1 <= len(value.encode("utf-8")) <= 32 or any(ord(c)<32 or ord(c)==127 for c in value):
        raise WifiError("WLAN-Name: 1–32 UTF-8-Bytes, keine Steuerzeichen.")
    return value


def validate_password(value, mode):
    if type(value) is not str or any(ord(c)<32 or ord(c)==127 for c in value):
        raise WifiError("Ungültiges WLAN-Passwort.")
    size = len(value.encode("utf-8"))
    if mode == "sae":
        if not 1 <= size <= 63:
            raise WifiError("WPA3-Passwort: 1–63 Bytes.")
    elif not (8 <= size <= 63 or re.fullmatch(r"[0-9a-fA-F]{64}",value)):
        raise WifiError("WPA2-Passwort: 8–63 Bytes oder 64 Hex-Zeichen.")
    return value


def valid_uuid(value):
    try:
        if type(value) is str and str(uuid.UUID(value)) == value:
            return value
    except ValueError:
        pass
    raise WifiError("Ungültiges WLAN-Profil.")


def validate_request(data):
    if not isinstance(data,dict) or type(data.get("op")) is not str:
        raise WifiError("Ungültige WLAN-Anfrage.")
    op = data["op"]
    fields = {
        "status": set(), "refresh": set(), "scan": set(), "offline_scan": set(),
        "offline_connect": {"uuid"}, "offline_add": {"ssid","password","mode","hidden","connect"},
        "offline_password": {"uuid","password"},
        "connect": {"uuid"}, "delete": {"uuid"}, "settings": {"uuid","priority","auto"},
        "add": {"ssid","password","mode","hidden","connect"}, "wps": {"ssid"},
        "password": {"uuid","password"},
    }
    if op not in fields or set(data) != fields[op]|{"op"}:
        raise WifiError("Ungültige WLAN-Aktion.")
    if "uuid" in data:
        valid_uuid(data["uuid"])
    if "ssid" in data:
        validate_ssid(data["ssid"])
    if op in ("add","offline_add"):
        if data["mode"] not in ("wpa-psk","sae") or type(data["hidden"]) is not bool or type(data["connect"]) is not bool:
            raise WifiError("Nur gesicherte WPA2-/WPA3-Personal-Netze sind unterstützt.")
        validate_password(data["password"],data["mode"])
        if op=="offline_add" and not data["connect"]:
            raise WifiError("Ungültige WLAN-Aktion.")
    if op in ("password","offline_password"):
        if type(data["password"]) is not str or not 1 <= len(data["password"].encode("utf-8")) <= 64:
            raise WifiError("Ungültiges WLAN-Passwort.")
    if op == "settings":
        if type(data["priority"]) is not int or not -999 <= data["priority"] <= 999 or type(data["auto"]) is not bool:
            raise WifiError("Priorität muss zwischen -999 und 999 liegen.")
    return op


class Backend:
    """D-Bus profile API, native autoconnect; all methods run in one worker."""
    def __init__(self):
        import dbus
        self.d = dbus
        self.bus = dbus.SystemBus(private=True)
        self.nm = self.interface(NM_PATH,BUS)
        self.settings = self.interface(NM_PATH+"/Settings",SETTINGS)
        self.device = self.nm.GetDeviceByIpIface(IFACE,timeout=5)
        self.wireless = self.interface(self.device,WIRELESS)

    def interface(self,path,interface):
        return self.d.Interface(self.bus.get_object(BUS,path),interface)

    def prop(self,path,interface,key):
        return self.interface(path,PROPS).Get(interface,key,timeout=4)

    def active_profile(self,strict=False):
        try:
            path = self.prop(self.device,DEVICE,"ActiveConnection")
            if str(path) != "/":
                return str(self.prop(path,ACTIVE,"Connection"))
        except self.d.DBusException:
            if strict:
                raise WifiError("Aktive WLAN-Verbindung konnte nicht sicher ermittelt werden.") from None
        return ""

    def profiles(self):
        active = self.active_profile()
        result = []
        for path in self.settings.ListConnections(timeout=5):
            try:
                config = self.interface(path,CONNECTION).GetSettings(timeout=4)
                conn = config.get("connection",{})
                if conn.get("type")!=WIFI_TYPE or conn.get("interface-name","") not in ("",IFACE):
                    continue
                wifi = config.get(WIFI_TYPE,{})
                if wifi.get("mode","infrastructure")!="infrastructure":
                    continue
                raw = bytes(wifi.get("ssid",[]))
                name = raw.decode("utf-8",errors="replace")
                sec = config.get(SEC,{})
                result.append({"uuid":str(conn["uuid"]),"ssid":name,"name":str(conn["id"]),
                               "priority":int(conn.get("autoconnect-priority",0)),
                               "auto":bool(conn.get("autoconnect",True)),"active":str(path)==active,
                               "mode":str(sec.get("key-mgmt","open")),
                               "path":str(path),"raw":raw})
            except (self.d.DBusException,KeyError,ValueError,TypeError):
                continue
        return sorted(result,key=lambda r:(not r["active"],-r["priority"],r["ssid"].casefold()))

    def networks(self):
        result = {}
        for path in self.wireless.GetAllAccessPoints(timeout=5):
            try:
                props = self.interface(path,PROPS).GetAll(AP,timeout=4)
                raw = bytes(props["Ssid"])
                if not raw or int(props.get("Mode",2))!=2:
                    continue
                ssid = raw.decode("utf-8")
                validate_ssid(ssid)
                flags = int(props["Flags"])
                sec = int(props["WpaFlags"])|int(props["RsnFlags"])
                # NM80211ApSecurityFlags: PSK 0x100, SAE 0x400.
                mode = "wpa-psk" if sec&0x100 else "sae" if sec&0x400 else "unsupported"
                row = {"ssid":ssid,"strength":int(props["Strength"]),"mode":mode,
                       "wps":bool(flags&4 and mode=="wpa-psk"),"ap_path":str(path)}
                previous = result.get(ssid)
                if not previous or row["strength"]>previous["strength"]:
                    result[ssid]=row
            except (self.d.DBusException,ValueError,WifiError,KeyError):
                continue
        return sorted(result.values(),key=lambda r:(-r["strength"],r["ssid"].casefold()))[:60]

    def snapshot(self):
        profiles = self.profiles()
        networks = self.networks()
        visible = {r["ssid"] for r in networks}
        return {
            "profiles":[{k:v for k,v in row.items() if k not in ("path","raw")} | {"visible":row["ssid"] in visible}
                        for row in profiles],
            "networks":[{k:v for k,v in row.items() if k!="ap_path"} |
                        {"saved":any(p["raw"]==row["ssid"].encode() for p in profiles)} for row in networks],
        }

    def scan(self):
        before = int(self.prop(self.device,WIRELESS,"LastScan"))
        try:
            self.wireless.RequestScan(self.d.Dictionary({},signature="sv"),timeout=5)
        except self.d.DBusException:
            # NM may throttle repeated scans. Use its cached results instead.
            return "WLAN-Liste aktualisiert (NetworkManager-Cache)."
        end = time.monotonic()+8
        while time.monotonic()<end:
            time.sleep(.5)
            if int(self.prop(self.device,WIRELESS,"LastScan"))>before:
                return "WLAN-Suche abgeschlossen."
        return "WLAN-Liste aktualisiert (Suche noch nicht vollständig)."

    def profile(self,id):
        row = next((p for p in self.profiles() if p["uuid"]==id),None)
        if row is None:
            raise WifiError("WLAN-Profil nicht gefunden.")
        return row

    def modify(self,id,*properties):
        # Only fixed property names are passed by the call sites below; UUID
        # checked and never any user-entered password on the command line.
        try:
            subprocess.run(["/usr/bin/nmcli","--wait","8","connection","modify","uuid",id,*properties],
                           check=True,capture_output=True,timeout=12)
        except (OSError,subprocess.SubprocessError):
            raise WifiError("NetworkManager konnte das Profil nicht aktualisieren.") from None

    def set_settings(self,id,priority,auto):
        row=self.profile(id)
        if not auto and row["path"]==self.active_profile(strict=True) and not any(p["uuid"]!=id and p["auto"] for p in self.profiles()):
            raise WifiError("Mindestens ein automatisches WLAN-Profil muss erhalten bleiben.")
        self.modify(id,"connection.autoconnect-priority",str(priority),"connection.autoconnect","yes" if auto else "no")
        return "WLAN-Einstellungen gespeichert."

    def delete(self,id):
        row=self.profile(id)
        if row["path"]==self.active_profile(strict=True):
            raise WifiError("Das aktuell verbundene WLAN kann nicht entfernt werden. Zuerst wechseln.")
        self.interface(row["path"],CONNECTION).Delete(timeout=8)
        return "WLAN-Profil entfernt."

    def create(self,ssid,mode,password,hidden,auto,wps=False):
        if any(p["raw"]==ssid.encode("utf-8") for p in self.profiles()):
            raise WifiError("WLAN bereits gespeichert. Profil auswählen oder Passwort ändern.")
        d=self.d
        id=str(uuid.uuid4())
        sec={"key-mgmt":d.String(mode),"psk-flags":d.UInt32(0),"wps-method":d.UInt32(4 if wps else 1)}
        if password is not None:
            sec["psk"]=d.String(password)
        config={
            "connection":{"id":d.String("MedClock: "+ssid),"uuid":d.String(id),"type":d.String(WIFI_TYPE),
                          "interface-name":d.String(IFACE),"autoconnect":d.Boolean(auto),
                          "autoconnect-priority":d.Int32(0)},
            WIFI_TYPE:{"ssid":d.ByteArray(ssid.encode()),"mode":d.String("infrastructure"),"hidden":d.Boolean(hidden)},
            SEC:sec,
            "ipv4":{"method":d.String("auto")},
            "ipv6":{"method":d.String("auto")},
        }
        # Explicit nested signature avoids inference problems with byte arrays.
        settings=d.Dictionary({key:d.Dictionary(value,signature="sv") for key,value in config.items()},signature="sa{sv}")
        path=self.settings.AddConnection(settings,timeout=10)
        return id,str(path)

    def ensure_offline(self):
        if int(self.prop(self.device,DEVICE,"State"))==100:
            raise WifiError("WLAN ist bereits verbunden.")

    def ipv4_ready(self):
        try:
            cfg=self.prop(self.device,DEVICE,"Ip4Config")
            if str(cfg)=="/":
                return False
            addresses=self.prop(cfg,BUS+".IP4Config","AddressData")
            return any(not (ipaddress.IPv4Address(str(a["address"])).is_link_local or
                            ipaddress.IPv4Address(str(a["address"])).is_unspecified) for a in addresses)
        except (self.d.DBusException,ValueError,KeyError):
            return False

    def activate(self,path,ap_path="/",wait=35,wps=False,offline=False,on_ready=None):
        """Checkpoint before any disruptive switch, roll back on failure."""
        d=self.d
        if offline:
            self.ensure_offline()
        try:
            checkpoint=self.nm.CheckpointCreate(d.Array([d.ObjectPath(self.device)],signature="o"),d.UInt32(wait+20),d.UInt32(0),timeout=5)
        except self.d.DBusException:
            raise WifiError("Sicherer WLAN-Wechsel derzeit nicht verfügbar.") from None
        accepted=False
        try:
            self.nm.ActivateConnection(d.ObjectPath(path),d.ObjectPath(self.device),d.ObjectPath(ap_path),timeout=8)
            started=time.monotonic()
            deadline=started+wait
            while time.monotonic()<deadline:
                if self.active_profile()==path and int(self.prop(self.device,DEVICE,"State"))==100 and self.ipv4_ready():
                    if wps:
                        # Confirm that WPS saved a reusable password. Never
                        # return or log the secret; delete the temporary profile
                        # if the supplicant/NM combination could not save it.
                        secrets=self.interface(path,CONNECTION).GetSecrets(SEC,timeout=5)
                        if not secrets.get(SEC,{}).get("psk"):
                            raise WifiError("WPS hat kein dauerhaftes Passwort gespeichert. Bitte manuell verbinden.")
                        self.interface(path,CONNECTION).Save(timeout=5)
                        del secrets
                    if wps:
                        profile=next((p for p in self.profiles() if p["path"]==path),None)
                        if profile is None:
                            raise WifiError("WPS-Profil nicht verfügbar.")
                        self.modify(profile["uuid"],"802-11-wireless-security.wps-method","disabled")
                    if on_ready is not None:
                        on_ready()
                    self.nm.CheckpointDestroy(checkpoint,timeout=5)
                    accepted=True
                    return
                state=int(self.prop(self.device,DEVICE,"State"))
                if state==120 and time.monotonic()-started>=3: # FAILED after activation has begun
                    break
                time.sleep(.75)
            raise WifiError("WLAN-Verbindung nicht bestätigt. Wiederherstellung wird versucht.")
        finally:
            if not accepted:
                try:
                    self.nm.CheckpointRollback(checkpoint,timeout=10)
                except self.d.DBusException:
                    # NM's independent checkpoint timer still attempts rollback.
                    pass

    def connect(self,id,offline=False):
        profile=self.profile(id)
        if profile["active"] and self.ipv4_ready():
            return "WLAN bereits verbunden."
        self.activate(profile["path"],offline=offline)
        return "WLAN verbunden. Taster 3 zeigt die IP-Adresse."

    def add(self,ssid,mode,password,hidden,connect,offline=False):
        id,path=self.create(ssid,mode,password,hidden,not connect)
        if not connect:
            return "WLAN gespeichert. Es wird bei Bedarf automatisch verwendet."
        try:
            self.activate(path,offline=offline,on_ready=lambda:self.modify(id,"connection.autoconnect","yes"))
        except Exception:
            self.remove_failed(path)
            raise
        return "WLAN verbunden und gespeichert."

    def remove_failed(self,path):
        try:
            if self.active_profile(strict=True)!=path:
                self.interface(path,CONNECTION).Delete(timeout=5)
        except (self.d.DBusException,WifiError):
            pass

    def wps(self,ssid):
        network=next((r for r in self.networks() if r["ssid"]==ssid and r["wps"]),None)
        if not network:
            raise WifiError("Dieses WLAN meldet kein WPS-PBC. Bitte Passwort eingeben.")
        id,path=self.create(ssid,"wpa-psk",None,False,False,wps=True)
        try:
            self.activate(path,network["ap_path"],wait=100,wps=True)
        except Exception:
            self.remove_failed(path)
            raise
        self.modify(id,"connection.autoconnect","yes")
        return "WPS erfolgreich. WLAN gespeichert."

    def password(self,id,password):
        row=self.profile(id)
        if row["mode"] not in ("wpa-psk","sae"):
            raise WifiError("Passwortänderung nur für WPA2-/WPA3-Personal.")
        validate_password(password,row["mode"])
        connection=self.interface(row["path"],CONNECTION)
        # Update only the selected personal profile. Password sent via D-Bus,
        # not as command arguments. Do not ask for the previous secret.
        config=connection.GetSettings(timeout=5)
        config[SEC]["psk"]=self.d.String(password)
        config[SEC]["psk-flags"]=self.d.UInt32(0)
        connection.Update(config,timeout=8)
        return "Passwort gespeichert. Es gilt ab der nächsten Verbindung."

    def repair_password(self,id,password):
        self.ensure_offline()
        row=self.profile(id)
        if row["mode"] not in ("wpa-psk","sae"):
            raise WifiError("Dieses WLAN kann nicht mit einem neuen Passwort eingerichtet werden.")
        validate_password(password,row["mode"])
        connection=self.interface(row["path"],CONNECTION)
        old=connection.GetSettings(timeout=5)
        try:
            previous=connection.GetSecrets(SEC,timeout=5).get(SEC,{})
        except self.d.DBusException:
            previous={}
        # Do not alter an existing known password permanently until IPv4
        # connectivity succeeds. NM keeps the on-disk profile unchanged
        # while the candidate settings are being tested in memory.
        if not previous.get("psk"):
            raise WifiError("Vorheriges Passwort nicht lesbar. Profil bleibt unverändert.")
        old[SEC]["psk"]=previous["psk"]
        new=self.d.Dictionary({k:self.d.Dictionary(dict(v),signature="sv") for k,v in old.items()},signature="sa{sv}")
        new[SEC]["psk"]=self.d.String(password)
        new[SEC]["psk-flags"]=self.d.UInt32(0)
        new["connection"]["autoconnect"]=self.d.Boolean(False)
        changed=False
        try:
            self.ensure_offline()
            connection.UpdateUnsaved(new,timeout=8)
            changed=True
            def save_verified():
                new["connection"]["autoconnect"]=self.d.Boolean(True)
                connection.Update(new,timeout=8)
            self.activate(row["path"],offline=True,on_ready=save_verified)
        except Exception:
            if changed:
                try:
                    connection.Update(old,timeout=8)
                except self.d.DBusException:
                    # Disk was untouched until the verified-save step.
                    pass
            raise
        return "WLAN verbunden und gespeichert."

    def close(self):
        self.bus.close()


class Broker:
    """One asynchronous operation at a time; trusted local socket only."""
    def __init__(self,factory=Backend,clock=time.monotonic):
        self.factory=factory
        self.clock=clock
        self.mutex=threading.Lock()
        self.jobs=queue.Queue(maxsize=1)
        self.updated=-100
        self.busy=""
        self.result=""
        self.error=False
        self.available=False
        self.revision=0
        self.data={"profiles":[],"networks":[]}
        self.thread=threading.Thread(target=self.work,daemon=True)
        self.thread.start()

    def describe(self):
        return self.data | {"available":self.available,"busy":self.busy,"message":self.result,
                            "error":self.error,"revision":self.revision}

    def enqueue(self,data):
        self.busy=data["op"]
        self.revision+=1
        self.jobs.put_nowait(data)

    def handle(self,data):
        op=validate_request(data)
        with self.mutex:
            if op=="status":
                if not self.busy and self.clock()-self.updated>8:
                    self.enqueue({"op":"refresh"})
                return self.describe()
            if self.busy:
                raise WifiError("WLAN-Vorgang läuft bereits. Bitte warten.")
            self.error=False
            self.result=""
            self.enqueue(data)
            return self.describe()

    def work(self):
        while True:
            job=self.jobs.get()
            backend=None
            message=""
            error=False
            available=False
            data=None
            try:
                backend=self.factory()
                available=True
                op=job["op"]
                offline=op.startswith("offline_")
                if offline:
                    backend.ensure_offline()
                    op=op.removeprefix("offline_")
                if op=="scan":
                    message=backend.scan()
                elif op=="add":
                    args=(job["ssid"],job["mode"],job["password"],job["hidden"],job["connect"])
                    message=backend.add(*args,offline=True) if offline else backend.add(*args)
                elif op=="wps":
                    message=backend.wps(job["ssid"])
                elif op=="password":
                    message=backend.repair_password(job["uuid"],job["password"]) if offline else backend.password(job["uuid"],job["password"])
                elif op=="connect":
                    message=backend.connect(job["uuid"],offline=True) if offline else backend.connect(job["uuid"])
                elif op=="settings":
                    message=backend.set_settings(job["uuid"],job["priority"],job["auto"])
                elif op=="delete":
                    message=backend.delete(job["uuid"])
            except WifiError as exc:
                message=str(exc)
                error=True
            except Exception:
                # Do not print exceptions: some D-Bus errors embed settings.
                message="WLAN-Vorgang fehlgeschlagen. Verbindung prüfen oder Passwort manuell eingeben."
                error=True
            finally:
                job.clear()
                if backend is not None:
                    try:
                        data=backend.snapshot()
                    except Exception:
                        available=False
                        if not error:
                            message="WLAN-Status momentan nicht verfügbar."
                            error=True
                    finally:
                        try:
                            backend.close()
                        except Exception:
                            pass
                with self.mutex:
                    if data is not None:
                        self.data=data
                    self.available=available
                    if message:
                        self.result=message
                        self.error=error
                    self.updated=self.clock()
                    self.busy=""
                    self.revision+=1


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(3)
        try:
            _,uid,_=struct.unpack("3i",self.request.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize("3i")))
            if uid!=self.server.allowed_uid:
                return
            raw=self.rfile.readline(MAX_REQUEST+1)
            if not raw.endswith(b"\n") or len(raw)>MAX_REQUEST:
                raise WifiError("Ungültige Anfrage.")
            response={"ok":True,"state":self.server.broker.handle(json.loads(raw))}
        except WifiError as exc:
            response={"ok":False,"error":str(exc)}
        except Exception:
            response={"ok":False,"error":"WLAN-Dienst momentan nicht verfügbar."}
        try:
            self.wfile.write(json.dumps(response,ensure_ascii=True).encode()+b"\n")
        except OSError:
            pass


class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads=True
    request_queue_size=8


def main():
    if os.geteuid()!=0 or len(sys.argv)!=2 or int(os.environ.get("LISTEN_PID","0"))!=os.getpid() or os.environ.get("LISTEN_FDS")!="1":
        raise SystemExit("Nur via systemd-Socket starten.")
    server=Server("/run/medclock-wifi.sock",Handler,bind_and_activate=False)
    server.socket.close()
    server.socket=socket.socket(fileno=3)
    server.allowed_uid=pwd.getpwnam(sys.argv[1]).pw_uid
    server.broker=Broker()
    server.serve_forever()


if __name__=="__main__":
    main()
