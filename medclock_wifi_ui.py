"""Small-screen WLAN setup flow, independent of scheduling and GPIO."""
import string
from dataclasses import dataclass, field
from medclock_wifi import EMPTY

KEYS = {
    "lower": string.ascii_lowercase,
    "upper": string.ascii_uppercase,
    "digits": string.digits + string.punctuation[:16],
    "symbols": string.punctuation[16:],
}


@dataclass
class WifiFlow:
    data: dict = field(default_factory=lambda:dict(EMPTY))
    selected: dict = field(default_factory=dict)
    offset: int = 0
    pending: object = field(default=None,repr=False)
    password: str = field(default="",repr=False)
    reveal: bool = False
    key_page: str = "lower"
    wait_op: str = ""
    accepted: bool = False
    target: str = ""
    message: str = ""
    error: bool = False
    revision: int = 0

    def change(self):
        self.revision+=1

    def begin(self):
        self.password=""
        self.reveal=False
        self.selected={}
        self.offset=0
        self.message=""
        self.error=False
        self.wait_op=""
        self.accepted=False
        self.data=dict(EMPTY)
        self.change()

    def cancel(self):
        self.password=""
        self.reveal=False
        self.selected={}
        self.wait_op=""
        self.accepted=False
        self.pending={"op":"lock"}
        self.change()

    def submit(self,op,target,**args):
        self.wait_op=op
        self.accepted=False
        self.target=target
        self.message=""
        self.error=False
        self.pending={"op":op,**args}
        self.change()
        return "wifi_busy"

    def rows(self,screen):
        rows=self.data.get("networks",[]) if screen=="wifi_list" else self.data.get("profiles",[])
        return rows[self.offset:self.offset+2]

    def buttons(self,screen,B):
        def button(action,label,rect,primary=False,warning=False,subtitle=""):
            return B(action,label,rect,primary,warning,subtitle)
        bottom=(12,177,296,52)
        if screen=="wifi_confirm":
            return (button("wifi_unlock","Freigeben",(12,111,296,53),True),
                    button("wifi_exit","Abbrechen",bottom))
        if screen=="wifi_menu":
            return (button("wifi_scan","WLAN suchen",(12,45,296,51),True),
                    button("wifi_saved","Gespeicherte WLANs",(12,102,296,51)),
                    button("wifi_exit","Beenden",bottom))
        if screen in ("wifi_list","wifi_saved"):
            rows=self.rows(screen)
            buttons=[]
            for i,row in enumerate(rows):
                if screen=="wifi_list":
                    subtitle=("Gespeichert" if row.get("saved") else "WPA2/WPA3" if row.get("mode")!="unsupported" else "Nicht unterstützt")+f" · {row.get('strength',0)} %"
                else:
                    subtitle="Verbunden" if row.get("active") else "Automatisch" if row.get("auto") else "Manuell"
                    if row.get("visible") and not row.get("active"):
                        subtitle+=" · Verfügbar"
                buttons.append(button("wifi_pick:"+(row["ssid"] if screen=="wifi_list" else row["uuid"]),row.get("ssid") or row.get("name") or "WLAN",
                                      (12,36+66*i,296,60),bool(row.get("active")),subtitle=subtitle))
            count=len(self.data.get("networks",[]) if screen=="wifi_list" else self.data.get("profiles",[]))
            if self.offset>0:
                buttons.append(button("wifi_prev","<",(12,177,76,52)))
            buttons.append(button("wifi_menu","Zurück",(94,177,132,52),True))
            if self.offset+2<count:
                buttons.append(button("wifi_next",">",(232,177,76,52)))
            return tuple(buttons)
        if screen=="wifi_choose":
            out=[button("wifi_password","Passwort eingeben",(12,71,296,48),True)]
            if self.selected.get("wps"):
                out.append(button("wifi_wps","WPS am Router",(12,124,296,48)))
            out.append(button("wifi_list","Zurück",bottom))
            return tuple(out)
        if screen=="wifi_profile":
            return (button("wifi_connect","Verbinden",(12,109,296,54),True),
                    button("wifi_menu","Zurück",bottom))
        if screen=="wifi_wps_confirm":
            return (button("wifi_wps_start","WPS starten",(12,111,296,53),True),
                    button("wifi_choose","Zurück",bottom))
        if screen=="wifi_password":
            buttons=[button("wifi_choose","<",(5,3,40,28)),
                     button("wifi_reveal","Aus" if self.reveal else "Zeig",(266,3,49,28))]
            keys=[("wifi_key:"+str(ord(c)),c) for c in KEYS[self.key_page]]
            keys += [("wifi_key:32","Leer"),("wifi_erase","<-")]
            for i,(action,label) in enumerate(keys):
                buttons.append(button(action,label,(5+45*(i%7),34+35*(i//7),42,33)))
            buttons.extend((button("wifi_case","ABC" if self.key_page!="upper" else "abc",(5,185,76,49)),
                            button("wifi_digits","123",(83,185,76,49)),
                            button("wifi_symbols","Sym",(161,185,76,49)),
                            button("wifi_save","OK",(239,185,76,49),True)))
            return tuple(buttons)
        if screen=="wifi_busy":
            return (button("wifi_exit","Zur Uhr",bottom),)
        if screen=="wifi_result":
            return (button("wifi_menu","Weitere WLANs",(12,115,296,50),True),
                    button("wifi_exit","Zur Uhr",bottom))
        return ()

    def activate(self,screen,action):
        self.change()
        if action=="wifi_exit":
            self.cancel()
            return "home"
        if action=="wifi_unlock":
            return self.submit("unlock","wifi_menu")
        if action=="wifi_scan":
            self.offset=0
            return self.submit("scan","wifi_list")
        if action=="wifi_saved":
            self.offset=0
            # A status snapshot is automatically refreshed; do not interfere
            # with an in-flight job when opening the stored list.
            return "wifi_saved"
        if action=="wifi_prev":
            self.offset=max(0,self.offset-2)
            return screen
        if action=="wifi_next":
            self.offset+=2
            return screen
        if action.startswith("wifi_pick:"):
            rows=self.rows(screen)
            key=action.split(":",1)[1]
            field="ssid" if screen=="wifi_list" else "uuid"
            row=next((r for r in rows if r[field]==key),None)
            if row is None:
                return screen
            if screen=="wifi_saved" or row.get("saved"):
                self.selected=dict(row if screen=="wifi_saved" else next(
                    (p for p in self.data["profiles"] if p["ssid"]==row["ssid"]),{}))
                if self.selected.get("uuid"):
                    return "wifi_profile"
                return screen
            if row.get("mode")=="unsupported":
                self.message="Nur gesicherte WPA2-/WPA3-Netze."
                self.error=True
                return "wifi_result"
            self.selected=dict(row)
            self.password=""
            self.key_page="lower"
            self.reveal=False
            return "wifi_choose"
        if action=="wifi_password":
            self.password=""
            self.key_page="lower"
            self.reveal=False
            return "wifi_password"
        if action=="wifi_reveal":
            self.reveal=not self.reveal
            return screen
        if action=="wifi_case":
            self.key_page="upper" if self.key_page=="lower" else "lower"
            return screen
        if action=="wifi_digits":
            self.key_page="digits"
            return screen
        if action=="wifi_symbols":
            self.key_page="symbols"
            return screen
        if action=="wifi_erase":
            self.error=False
            self.password=self.password[:-1]
            return screen
        if action.startswith("wifi_key:"):
            self.error=False
            if len(self.password.encode())<64:
                self.password+=chr(int(action.split(":")[1]))
            return screen
        if action=="wifi_save":
            password=self.password
            size=len(password.encode())
            valid=(1<=size<=63) if self.selected.get("mode")=="sae" else (8<=size<=63 or size==64 and all(c in string.hexdigits for c in password))
            if not valid:
                self.error=True
                self.message="Passwort prüfen"
                return screen
            self.password=""
            self.reveal=False
            return self.submit("add","wifi_result",ssid=self.selected["ssid"],mode=self.selected["mode"],
                               password=password,hidden=False,connect=True)
        if action=="wifi_connect":
            return self.submit("connect","wifi_result",uuid=self.selected["uuid"])
        if action=="wifi_wps":
            return "wifi_wps_confirm"
        if action=="wifi_wps_start":
            return self.submit("wps","wifi_result",ssid=self.selected["ssid"])
        if screen=="wifi_password":
            self.password=""
            self.reveal=False
        if action=="wifi_menu":
            self.offset=0
        return action

    def receive(self,screen,op,data,error):
        # Keep Wi-Fi data out of the medication state and ignore late replies
        # after an alarm interrupted the setup screen.
        if not screen.startswith("wifi_"):
            return screen
        if data is not None:
            if data!=self.data:
                self.data=data
                self.change()
        if error:
            if op==self.wait_op or (op=="status" and screen=="wifi_busy"):
                self.message=error
                self.error=True
                self.wait_op=""
                self.accepted=False
                self.password=""
                self.change()
                return "wifi_result"
            return screen
        if op==self.wait_op:
            self.accepted=True
        if self.wait_op and self.accepted and data is not None and not data["busy"]:
            target=self.target
            self.message=data.get("message","")
            self.error=bool(data.get("error"))
            self.wait_op=""
            self.accepted=False
            self.change()
            return "wifi_result" if self.error else target
        if self.wait_op=="unlock" and self.accepted and data is not None:
            # Unlock is immediate even when the initial read-only refresh runs.
            self.wait_op=""
            self.accepted=False
            self.change()
            return "wifi_menu"
        if screen not in ("wifi_confirm","wifi_busy","wifi_result") and data is not None and data["remaining"]<=0:
            self.cancel()
            return "home"
        return screen

    def display_password(self):
        return (self.password if self.reveal else "*"*len(self.password))[-31:]
