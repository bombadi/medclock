"""Unprivileged, bounded local Wi-Fi broker client."""
import json
import socket
import threading
from queue import Queue, Empty

SOCKET_PATH="/run/medclock-wifi.sock"
EMPTY={"available":False,"busy":"","message":"","error":False,"remaining":0,
       "revision":0,"profiles":[],"networks":[]}


def wifi_call(op,**args):
    try:
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as client:
            client.settimeout(2)
            client.connect(SOCKET_PATH)
            client.sendall(json.dumps({"op":op,**args},ensure_ascii=True).encode()+b"\n")
            with client.makefile("rb") as stream:
                result=json.loads(stream.readline(262144))
        if result.get("ok") is True and isinstance(result.get("state"),dict):
            return result["state"],""
        return None,result.get("error","WLAN-Dienst nicht verfügbar.")
    except (OSError,ValueError,TypeError,AttributeError):
        return None,"WLAN-Dienst nicht verfügbar. Installation prüfen."


class WifiClient:
    """IPC never blocks the framebuffer/reminder loop."""
    def __init__(self):
        self.requests=Queue(maxsize=3)
        self.results=Queue()
        self.stop=threading.Event()
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def send(self,op,**args):
        try:
            self.requests.put_nowait((op,args))
            return True
        except Exception:
            return False

    def run(self):
        while not self.stop.is_set():
            try:
                op,args=self.requests.get(timeout=.3)
            except Empty:
                continue
            state,error=wifi_call(op,**args)
            args.clear()
            self.results.put((op,state,error))

    def receive(self):
        try:
            return self.results.get_nowait()
        except Empty:
            return None

    def close(self):
        self.stop.set()
