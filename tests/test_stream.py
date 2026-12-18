
import requests
import vlc
import time

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


BASE_URL = "http://127.0.0.1:8000"
FILE_ID = "d8415d55-95e4-47d6-b4d0-e53fb740f725"


TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxOTIwNDA0MC1hYTcyLTRlODgtYTMwYS0wZjJiYjgwM2I0ZGIiLCJ0eXBlIjoiYWNjZXNzIiwianRpIjoiaFZXQ3U2NUpSbUV6dlk0em0wVmFXWGRQVUxOc3FlS1l1cjV6N25pc3RFVSIsImlhdCI6MTc5NzMzNjU5NCwiZXhwIjoxNzk3MzQwMTk0fQ.djyjFMKBgQ5Zv-Sn-MoUkOT-dKzHIjGT8Yt65y3CWYw"
STREAM_URL = f"{BASE_URL}/stream/{FILE_ID}"

LOCAL_HOST = "127.0.0.1"
LOCAL_PORT = 8765


# ==========================================
# LOCAL AUTHENTICATED STREAM PROXY
# ==========================================

class StreamProxy(BaseHTTPRequestHandler):

    def forward_request(self, method):

        headers = {
            "Authorization": f"Bearer {TOKEN}",
        }

        # Forward VLC's range requests to HOMEXA
        for header in ("Range", "If-Range"):
            value = self.headers.get(header)
            if value:
                headers[header] = value

        print(f"\nVLC requested: {method}")
        print("Range:", headers.get("Range", "Full stream"))

        try:
            response = requests.request(
                method=method,
                url=STREAM_URL,
                headers=headers,
                stream=True,
                timeout=(10, 60),
            )

            print("HOMEXA status:", response.status_code)

            self.send_response(response.status_code)

            forwarded_headers = [
                "Content-Type",
                "Content-Length",
                "Content-Range",
                "Accept-Ranges",
                "Content-Disposition",
                "Cache-Control",
            ]

            for header in forwarded_headers:
                value = response.headers.get(header)

                if value:
                    self.send_header(header, value)

            self.send_header("Connection", "close")
            self.end_headers()

            if method == "GET" and response.status_code not in (204, 304):
                for chunk in response.iter_content(
                    chunk_size=64 * 1024
                ):
                    if chunk:
                        self.wfile.write(chunk)

            response.close()

        except (requests.RequestException, BrokenPipeError, ConnectionResetError) as error:
            print("Proxy error:", error)

    def do_GET(self):
        self.forward_request("GET")

    def do_HEAD(self):
        self.forward_request("HEAD")

    def log_message(self, format, *args):
        pass


# ==========================================
# START PROXY
# ==========================================

server = ThreadingHTTPServer(
    (LOCAL_HOST, LOCAL_PORT),
    StreamProxy
)

print("Starting HOMEXA stream proxy...")
print(f"Local URL: http://{LOCAL_HOST}:{LOCAL_PORT}/video")

import threading

proxy_thread = threading.Thread(
    target=server.serve_forever,
    daemon=True
)

proxy_thread.start()


# ==========================================
# VLC PLAYER
# ==========================================

instance = vlc.Instance()
player = instance.media_player_new()

media = instance.media_new(
    f"http://{LOCAL_HOST}:{LOCAL_PORT}/video"
)

player.set_media(media)

print("\nOpening VLC player...")
player.play()

print("Waiting for video playback...")
print("Press CTRL+C to stop.")

try:
    while True:

        state = player.get_state()

        if state == vlc.State.Error:
            print("\nVLC playback error.")
            break

        if state == vlc.State.Ended:
            print("\nVideo finished.")
            break

        if state == vlc.State.Playing:
            print(
                f"\rPlaying: {player.get_time() / 1000:.1f}s",
                end=""
            )

        time.sleep(1)

except KeyboardInterrupt:
    print("\nStopping playback...")

finally:
    player.stop()
    player.release()
    instance.release()

    server.shutdown()
    server.server_close()

    print("\nStream proxy stopped.")