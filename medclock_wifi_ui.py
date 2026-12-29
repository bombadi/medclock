"""Offline-only WLAN recovery: select a network, then enter its password."""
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
        self.cancel()
        self.data=dict(EMPTY)
        self.offset=0
        self.message=""
        self.error=False
        return self.submit("offline_scan","wifi_list")

    def cancel(self):
        self.password=""
        self.reveal=False
        self.selected={}
        self.wait_op=""
        self.accepted=False
        self.pending=None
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

    def networks(self):
        # Existing secured networks and supported new personal networks only.
        return [r for r in self.data.get("networks",[]) if r.get("saved") or r.get("mode") in ("wpa-psk","sae")]

    def rows(self,screen=None):
        return self.networks()[self.offset:self.offset+2]

    def buttons(self,screen,B):
        def button(action,label,rect,primary=False,warning=False,subtitle=""):
            return B(action,label,rect,primary,warning,subtitle)
        bottom=(12,177,296,52)
        if screen=="wifi_list":
            buttons=[]
            for i,row in enumerate(self.rows()):
                subtitle=("Gespeichert · " if row.get("saved") else "")+f"{row.get('strength',0)} %"
                buttons.append(button("wifi_pick:"+row["ssid"],row["ssid"],
                                      (12,36+66*i,296,60),subtitle=subtitle))
            if self.offset>0:
                buttons.append(button("wifi_prev","<",(7,177,48,52)))
            buttons.append(button("wifi_scan","Suchen",(59,177,97,52)))
            buttons.append(button("wifi_exit","Zur Uhr",(160,177,97,52),True))
            if self.offset+2<len(self.networks()):
                buttons.append(button("wifi_next",">",(261,177,52,52)))
            return tuple(buttons)
        if screen=="wifi_password":
            buttons=[button("wifi_list","<",(5,3,40,28)),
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
            if self.error:
                return (button("wifi_list","WLAN auswählen",(12,115,296,50),True),
                        button("wifi_exit","Zur Uhr",bottom))
            return (button("wifi_exit","Zur Uhr",bottom,True),)
        return ()

    def keyboard(self,notice=""):
        self.password=""
        self.key_page="lower"
        self.reveal=False
        self.error=bool(notice)
        self.message=notice
        self.change()
        return "wifi_password"

    def activate(self,screen,action):
        self.change()
        if action=="wifi_exit":
            self.cancel()
            return "home"
        if action=="wifi_list":
            self.password=""
            self.reveal=False
            self.error=False
            return "wifi_list"
        if action=="wifi_scan":
            self.offset=0
            return self.submit("offline_scan","wifi_list")
        if action=="wifi_prev":
            self.offset=max(0,self.offset-2)
            return screen
        if action=="wifi_next":
            self.offset+=2
            return screen
        if action.startswith("wifi_pick:"):
            ssid=action.split(":",1)[1]
            row=next((r for r in self.rows() if r["ssid"]==ssid),None)
            if row is None:
                return screen
            saved=next((p for p in self.data.get("profiles",[]) if p["ssid"]==ssid),None)
            self.selected=dict(row)
            if saved is not None:
                self.selected.update(uuid=saved["uuid"],mode=saved["mode"])
                return self.submit("offline_connect","wifi_result",uuid=saved["uuid"])
            if row.get("mode") not in ("wpa-psk","sae"):
                self.message="Nur gesicherte WPA2-/WPA3-Netze."
                self.error=True
                return "wifi_result"
            return self.keyboard()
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
            if self.selected.get("uuid"):
                return self.submit("offline_password","wifi_result",uuid=self.selected["uuid"],password=password)
            return self.submit("offline_add","wifi_result",ssid=self.selected["ssid"],mode=self.selected["mode"],
                               password=password,hidden=False,connect=True)
        return screen

    def receive(self,screen,op,data,error):
        if not screen.startswith("wifi_"):
            return screen
        if data is not None and data!=self.data:
            self.data=data
            self.change()
        if error:
            if op==self.wait_op or (op=="status" and screen=="wifi_busy" and self.accepted):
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
            finished=self.wait_op
            self.message=data.get("message","")
            self.error=bool(data.get("error"))
            self.wait_op=""
            self.accepted=False
            self.change()
            # If a stored personal profile failed, offer replacement password
            # immediately instead of making the user remove the profile.
            if self.error and finished in ("offline_connect","offline_password") and self.selected.get("mode") in ("wpa-psk","sae"):
                return self.keyboard("Passwort erneut eingeben")
            if self.error and finished=="offline_add":
                return self.keyboard("Passwort erneut eingeben")
            return "wifi_result" if self.error else target
        return screen

    def display_password(self):
        return (self.password if self.reveal else "*"*len(self.password))[-31:]
