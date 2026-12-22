import json
import os
import socket
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


state = {
    "reservation": None,
    "next_index": 0,
    "next_responses": [],
    "duplicates": [],
    "started": [],
    "stream_bytes": 0,
}
lock = threading.Lock()
first_started = threading.Event()
paths = ["/media/a.wav", "/media/b.wav", "/media/c.wav"]
double_skip_paths = ["/media/a.wav", "/media/b.wav", "/media/c.wav", "/media/low_a.wav", "/media/low_b.wav"]


class Backend(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        pass

    def do_GET(self):
        if self.path != "/api/v1/liquidsoap/next":
            self.send_error(404)
            return
        with lock:
            if os.environ.get("TEST_SKIP") == "double_skip":
                if state["next_index"] < len(double_skip_paths):
                    path = double_skip_paths[state["next_index"]]
                    state["next_index"] += 1
                else:
                    path = None
            else:
                path = state["reservation"]
                if path:
                    state["duplicates"].append(path)
                elif state["next_index"] < len(paths):
                    path = paths[state["next_index"]]
                    state["next_index"] += 1
                    state["reservation"] = path
            if path is not None:
                state["next_responses"].append(path)
        if path is None:
            self.send_error(503)
            return
        body = f"{path}\n".encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path != "/api/v1/liquidsoap/started":
            self.send_error(404)
            return
        length = int(self.headers["Content-Length"])
        payload = json.loads(self.rfile.read(length))
        with lock:
            state["started"].append(payload)
            if state["reservation"] == payload["path"]:
                state["reservation"] = None
        first_started.set()
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"{}")


class Icecast(BaseHTTPRequestHandler):
    def log_message(self, _format, *_args):
        pass

    def do_PUT(self):
        self.send_response(200)
        self.end_headers()
        self.connection.settimeout(1)
        with open("/media/stream.opus", "wb") as stream:
            while True:
                try:
                    chunk = self.connection.recv(65536)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                stream.write(chunk)
                with lock:
                    state["stream_bytes"] += len(chunk)

    do_SOURCE = do_PUT


backend = ThreadingHTTPServer(("127.0.0.1", 18080), Backend)
icecast = ThreadingHTTPServer(("127.0.0.1", 18000), Icecast)
backend.daemon_threads = True
icecast.daemon_threads = True
for server in (backend, icecast):
    threading.Thread(target=server.serve_forever, daemon=True).start()


def telnet_command(command):
    with socket.create_connection(("127.0.0.1", 11234), timeout=3) as connection:
        connection.settimeout(3)
        connection.sendall(f"{command}\n".encode())
        response = b""
        while not response.endswith(b"END\r\n") and not response.endswith(b"END\n"):
            chunk = connection.recv(4096)
            if not chunk:
                break
            response += chunk
        return response.decode(errors="replace")


env = os.environ.copy()
env.update({
    "ADAPTIVE_CROSSFADE": "true",
    "BACKEND_URL": "http://127.0.0.1:18080",
    "LIQUIDSOAP_API_TOKEN": "test-token",
    "ICECAST_HOST": "127.0.0.1",
    "ICECAST_PORT": "18000",
    "ICECAST_SOURCE_PASSWORD": "test-password",
    "LIQUIDSOAP_HARBOR_PORT": "18005",
    "LIQUIDSOAP_TELNET_PORT": "11234",
})

with open("/media/liquidsoap.log", "w", encoding="utf-8") as log:
    process = subprocess.Popen(
        ["liquidsoap", "/etc/liquidsoap/radio.liq"],
        env=env,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    try:
        if first_started.wait(45):
            state["manual_push"] = telnet_command("help manual_fx.push")
            state["transition_push"] = telnet_command("help transition_fx.push")
            skip = os.environ.get("TEST_SKIP", "none")
            if skip == "double_skip":
                time.sleep(2.5)
                state["skip_response"] = telnet_command("radio.skip /media/fx/test fx.wav")
                time.sleep(1.5)
                state["second_skip_response"] = telnet_command("radio.skip /media/fx/test fx.wav")
                time.sleep(12)
            elif skip in ("with_fx", "without_fx"):
                time.sleep(3)
                command = "radio.skip /media/fx/test fx.wav" if skip == "with_fx" else "radio.skip"
                state["skip_response"] = telnet_command(command)
                time.sleep(13)
            else:
                time.sleep(16)
        else:
            state["error"] = "La première piste n'a pas démarré."
    finally:
        process.terminate()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        backend.shutdown()
        icecast.shutdown()

with open("/media/integration.json", "w", encoding="utf-8") as output:
    json.dump(state, output)
