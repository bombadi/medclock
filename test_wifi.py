"""WLAN broker, read-only/physical gating, failure rollback, and UI tests."""
import importlib.util
import os
import tempfile
import time
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

from medclock_wifi_service import Backend, Broker, WifiError, validate_request, validate_password, MAX_REQUEST, Server, Handler
from medclock_wifi import EMPTY, wifi_call
from medclock_state import AppState
from medclock_store import Alarm

ID="11111111-1111-4111-8111-111111111111"
PASS="A private WiFi password!"


class FakeBackend:
    def __init__(self):
        self.calls=[]
        self.result={"profiles":[],"networks":[]}
    def snapshot(self):
        return self.result
    def close(self):
        pass
    def add(self,*args):
        self.calls.append(("add",args[0],args[4]))
        self.result={"profiles":[{"uuid":ID,"ssid":args[0],"auto":True,"active":False,"priority":0}],"networks":[]}
        return "Gespeichert"
    def scan(self):
        self.calls.append(("scan",))
        return "Gefunden"
    def set_settings(self,*args):
        self.calls.append(("settings",*args))
        return "Gespeichert"


def idle(broker):
    deadline=time.monotonic()+2
    while time.monotonic()<deadline:
        with broker.mutex:
            if not broker.busy:
                return broker.describe()
        time.sleep(.005)
    raise AssertionError("worker did not finish")


class WifiTests(unittest.TestCase):
    def test_validation_bounds_and_no_arbitrary_action(self):
        args={"op":"add","ssid":"Swisscom: Gäste","password":PASS,
              "mode":"wpa-psk","hidden":False,"connect":False}
        self.assertEqual(validate_request(args),"add")
        for update in ({"ssid":"?"*33},{"ssid":"\n"},{"password":"short"},{"mode":"open"},
                       {"op":"shell"},{"interface":"eth0"},{"connect":1}):
            with self.assertRaises(WifiError):
                validate_request(args|update)
        self.assertEqual(validate_password("a"*64,"wpa-psk"),"a"*64)
        with self.assertRaises(WifiError):
            validate_password("z"*64,"wpa-psk")
        with self.assertRaises(WifiError):
            validate_request({"op":"settings","uuid":ID,"priority":1000,"auto":True})
        with self.assertRaises(WifiError):
            validate_request({"op":"delete","uuid":"../../evil"})

    def test_physical_gate_expires_and_no_secrets_in_status(self):
        now=[20]
        backend=FakeBackend()
        broker=Broker(lambda:backend,lambda:now[0])
        args={"op":"add","ssid":"Home","password":PASS,"mode":"wpa-psk","hidden":False,"connect":False}
        with self.assertRaises(WifiError):
            broker.handle(args.copy())
        broker.handle({"op":"unlock"})
        broker.handle(args.copy())
        result=idle(broker)
        self.assertEqual(result["profiles"][0]["ssid"],"Home")
        self.assertNotIn(PASS,str(result))
        self.assertEqual(backend.calls,[("add","Home",False)])
        now[0]=321
        with self.assertRaises(WifiError):
            broker.handle({"op":"settings","uuid":ID,"priority":100,"auto":True})
        broker.handle({"op":"unlock"})
        broker.handle({"op":"lock"})
        with self.assertRaises(WifiError):
            broker.handle({"op":"scan"})

    def test_no_parallel_actions(self):
        gate=threading.Event()
        backend=FakeBackend()
        def blocked_scan():
            gate.wait(1)
            return "Gescannt"
        backend.scan=blocked_scan
        broker=Broker(lambda:backend)
        broker.handle({"op":"unlock"})
        broker.handle({"op":"scan"})
        try:
            with self.assertRaises(WifiError):
                broker.handle({"op":"delete","uuid":ID})
            self.assertEqual(broker.handle({"op":"status"})["busy"],"scan")
            broker.handle({"op":"lock"})
        finally:
            gate.set()
        idle(broker)
        self.assertEqual(broker.describe()["remaining"],0)

    def test_local_socket_protocol(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=str(Path(tmp)/"test.sock")
            try:
                server=Server(path,Handler)
            except PermissionError:
                self.skipTest("Unix socket binding is blocked in this test sandbox")
            server.allowed_uid=os.getuid()
            server.broker=Broker(lambda:FakeBackend())
            thread=threading.Thread(target=server.serve_forever,daemon=True)
            thread.start()
            try:
                with patch("medclock_wifi.SOCKET_PATH",path):
                    result,error=wifi_call("status")
                    self.assertEqual(error,"")
                    self.assertIsNotNone(result)
                    result,error=wifi_call("delete",uuid=ID)
                    self.assertIsNone(result)
                    self.assertIn("freigeben",error)
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=1)

    def test_active_profile_deletion_prohibited_and_nonsecret_modify(self):
        b=object.__new__(Backend)
        b.profiles=lambda:[{"uuid":ID,"active":True,"path":"/p","auto":True}]
        b.active_profile=lambda **kwargs:"/p"
        with self.assertRaises(WifiError):
            b.delete(ID)
        with self.assertRaises(WifiError):
            b.set_settings(ID,0,False)
        with patch("medclock_wifi_service.subprocess.run") as run:
            b.set_settings(ID,100,True)
            self.assertEqual(run.call_args.args[0],
                ["/usr/bin/nmcli","--wait","8","connection","modify","uuid",ID,
                 "connection.autoconnect-priority","100","connection.autoconnect","yes"])

    def test_activation_failure_uses_checkpoint_rollback(self):
        b=object.__new__(Backend)
        b.d=MagicMock()
        b.d.DBusException=OSError
        b.d.ObjectPath=lambda x:x
        b.d.Array=lambda x,**kwargs:x
        b.d.UInt32=int
        b.nm=MagicMock()
        b.nm.CheckpointCreate.return_value="/cp"
        b.device="/dev"
        b.active_profile=lambda:"/old"
        b.prop=lambda *args:120
        with patch("medclock_wifi_service.time.monotonic",side_effect=[0,0,4,40]), patch("medclock_wifi_service.time.sleep"):
            with self.assertRaises(WifiError):
                b.activate("/new",wait=30)
        b.nm.CheckpointRollback.assert_called_once_with("/cp",timeout=10)
        b.nm.CheckpointDestroy.assert_not_called()

    def test_activation_success_keeps_checkpoint_only_after_ipv4(self):
        b=object.__new__(Backend)
        b.d=MagicMock()
        b.d.DBusException=OSError
        b.d.ObjectPath=lambda x:x
        b.d.Array=lambda x,**kwargs:x
        b.d.UInt32=int
        b.nm=MagicMock()
        b.nm.CheckpointCreate.return_value="/cp"
        b.device="/dev"
        b.active_profile=lambda:"/new"
        b.prop=lambda *args:100
        b.ipv4_ready=lambda:True
        b.activate("/new")
        b.nm.CheckpointDestroy.assert_called_once_with("/cp",timeout=5)
        b.nm.CheckpointRollback.assert_not_called()

    def test_profile_creation_via_dbus_not_argv_and_duplicate(self):
        b=object.__new__(Backend)
        b.d=MagicMock()
        b.d.String=str
        b.d.Boolean=bool
        b.d.Int32=int
        b.d.UInt32=int
        b.d.ByteArray=bytes
        b.d.Dictionary=lambda x,**k:x
        b.settings=MagicMock()
        b.settings.AddConnection.return_value="/new"
        b.profiles=lambda:[]
        with patch("medclock_wifi_service.subprocess.run") as command:
            uid,path=b.create("Home: WLAN","wpa-psk",PASS,False,True)
            command.assert_not_called()
        config=b.settings.AddConnection.call_args.args[0]
        self.assertEqual(config["802-11-wireless"]["ssid"],b"Home: WLAN")
        self.assertEqual(config["802-11-wireless-security"]["psk"],PASS)
        self.assertTrue(config["connection"]["autoconnect"])
        self.assertEqual(config["connection"]["interface-name"],"wlan0")
        b.profiles=lambda:[{"raw":b"Home: WLAN"}]
        with self.assertRaises(WifiError):
            b.create("Home: WLAN","wpa-psk",PASS,False,True)

    def test_save_only_does_not_disconnect_existing_wifi(self):
        b=object.__new__(Backend)
        b.create=MagicMock(return_value=(ID,"/new"))
        b.activate=MagicMock()
        b.modify=MagicMock()
        b.remove_failed=MagicMock()
        b.add("Home","wpa-psk",PASS,True,False)
        b.create.assert_called_once_with("Home","wpa-psk",PASS,True,True)
        b.activate.assert_not_called()
        b.modify.assert_not_called()
        b.activate.side_effect=WifiError("activation failed")
        with self.assertRaises(WifiError):
            b.add("Home","wpa-psk",PASS,False,True)
        b.remove_failed.assert_called_once_with("/new")

    def test_wps_requires_selected_compatible_ap(self):
        b=object.__new__(Backend)
        b.networks=lambda:[{"ssid":"Home","wps":True,"ap_path":"/AP"}]
        b.create=MagicMock(return_value=(ID,"/new"))
        b.activate=MagicMock()
        b.modify=MagicMock()
        with self.assertRaises(WifiError):
            b.wps("Unrelated")
        b.create.assert_not_called()
        b.wps("Home")
        b.create.assert_called_once_with("Home","wpa-psk",None,False,False,wps=True)
        b.activate.assert_called_once_with("/new","/AP",wait=100,wps=True)

    def test_all_wifi_screen_draw_paths(self):
        import sys
        from datetime import datetime
        from medclock_store import ZONE
        display=MagicMock()
        display.HEIGHT,display.WIDTH,display.MASKS=240,320,(0xf800,0x07e0,0x001f,0)
        spec=importlib.util.spec_from_file_location("_wifi_ui_test",Path(__file__).with_name("medclock_ui.py"))
        module=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{"display_test":display}):
            spec.loader.exec_module(module)
        ui=object.__new__(module.MedClockUI)
        ui.text=MagicMock()
        ui.button=MagicMock()
        state=AppState()
        state.wifi.selected={"ssid":"Home","mode":"wpa-psk","wps":True}
        state.wifi.data=dict(EMPTY)|{"remaining":300,"networks":[{"ssid":"Home","mode":"wpa-psk","wps":True,"strength":90}]}
        for screen in ("wifi_confirm","wifi_menu","wifi_list","wifi_saved","wifi_choose","wifi_profile","wifi_password","wifi_wps_confirm","wifi_busy","wifi_result"):
            state.screen=screen
            ui.draw(state,datetime(2026,12,29,tzinfo=ZONE),True)
        self.assertTrue(ui.button.called)

    def test_tft_confirm_keyboard_and_real_alarm_priority(self):
        state=AppState()
        self.assertTrue(state.open_wifi_confirmation())
        self.assertEqual(state.screen,"wifi_confirm")
        self.assertIsNone(state.wifi.pending)
        self.assertTrue(state.activate("wifi_unlock"))
        self.assertEqual(state.wifi.pending["op"],"unlock")
        state.wifi.pending=None
        data=dict(EMPTY)|{"remaining":300,"available":True}
        state.screen=state.wifi.receive(state.screen,"unlock",data,"")
        self.assertEqual(state.screen,"wifi_menu")
        state.screen="wifi_list"
        state.wifi.data=data|{"networks":[{"ssid":"Swisscom","strength":85,"mode":"wpa-psk","wps":True}]}
        self.assertTrue(state.activate("wifi_pick:Swisscom"))
        self.assertTrue(state.activate("wifi_password"))
        for c in "abcdefgh":
            self.assertTrue(state.activate("wifi_key:"+str(ord(c))))
        self.assertEqual(state.wifi.display_password(),"*"*8)
        self.assertNotIn("abcdefgh",repr(state))
        self.assertTrue(state.activate("wifi_save"))
        self.assertEqual(state.wifi.pending["password"],"abcdefgh")
        self.assertEqual(state.wifi.password,"")
        self.assertTrue(state.set_alarm(Alarm(1,"2026-12-29","08:00",("A",),"pending")))
        self.assertEqual(state.screen,"alarm")
        self.assertEqual(state.wifi.pending,{"op":"lock"})
        self.assertFalse(state.open_wifi_confirmation())

    def test_tft_hit_targets_and_stable_ssid(self):
        state=AppState(screen="wifi_list")
        state.wifi.data=dict(EMPTY)|{"networks":[{"ssid":"A","mode":"wpa-psk"},{"ssid":"B","mode":"wpa-psk"}]}
        target=state.button_at((50,50))
        self.assertEqual(target,"wifi_pick:A")
        state.wifi.data["networks"].reverse()
        state.activate(target)
        self.assertEqual(state.wifi.selected["ssid"],"A")
        for screen in ("wifi_confirm","wifi_menu","wifi_list","wifi_saved","wifi_choose","wifi_profile","wifi_password","wifi_wps_confirm","wifi_busy","wifi_result"):
            state.screen=screen
            for btn in state.buttons():
                x,y,w,h=btn.rect
                self.assertLessEqual(x+w,320)
                self.assertLessEqual(y+h,240)
                self.assertGreaterEqual(x,0)
                self.assertGreaterEqual(y,0)
                self.assertEqual(state.button_at((x+w//2,y+h//2)),btn.action)


@unittest.skipUnless(importlib.util.find_spec("flask"),"Flask only installed on target")
class WifiWebTests(unittest.TestCase):
    def test_web_gate_routes_and_csrf(self):
        import ipaddress
        from medclock_web import create_app
        from medclock_store import Store
        import re
        with tempfile.TemporaryDirectory() as tmp:
            app=create_app(Store(tmp),"192.168.4.67",ipaddress.ip_network("192.168.4.0/24"))
            app.testing=True
            client=app.test_client()
            opts={"base_url":"http://192.168.4.67","environ_overrides":{"REMOTE_ADDR":"192.168.4.23"}}
            state=dict(EMPTY)|{"remaining":300,"available":True,"profiles":[{"uuid":ID,"ssid":"<& Network","name":"Name","auto":True,"active":True,"visible":True,"priority":0,"mode":"wpa-psk"}]}
            with patch("medclock_web.wifi_call",return_value=(state,"")) as rpc:
                response=client.get("/wlan",**opts)
                self.assertEqual(response.status_code,200)
                self.assertIn(b"&lt;&amp; Network",response.data)
                csrf=re.search(rb'name="csrf" value="([^"]+)"',response.data).group(1).decode()
                self.assertEqual(client.post("/wlan",data={"op":"unlock","csrf":csrf},**opts).status_code,400)
                self.assertEqual(client.post("/wlan",data={"op":"scan"},**opts).status_code,403)
                response=client.post("/wlan",data={"op":"add","ssid":"Home","password":PASS,"mode":"wpa-psk","csrf":csrf},**opts)
                self.assertEqual(response.status_code,302)
                self.assertEqual(rpc.call_args.args,("add",))
                self.assertEqual(rpc.call_args.kwargs["password"],PASS)
                self.assertFalse(rpc.call_args.kwargs["connect"])
                self.assertEqual(client.get("/wlan",base_url="http://evil.example",environ_overrides=opts["environ_overrides"]).status_code,403)
                self.assertEqual(client.get("/wlan",base_url=opts["base_url"],environ_overrides={"REMOTE_ADDR":"8.8.8.8"}).status_code,403)


if __name__=="__main__":
    unittest.main()
