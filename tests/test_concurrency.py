
import threading
import time
import requests

BASE_URL = "http://127.0.0.1:8000"

TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxOTIwNDA0MC1hYTcyLTRlODgtYTMwYS0wZjJiYjgwM2I0ZGIiLCJ0eXBlIjoiYWNjZXNzIiwianRpIjoiaFZXQ3U2NUpSbUV6dlk0em0wVmFXWGRQVUxOc3FlS1l1cjV6N25pc3RFVSIsImlhdCI6MTc5NzMzNjU5NCwiZXhwIjoxNzk3MzQwMTk0fQ.djyjFMKBgQ5Zv-Sn-MoUkOT-dKzHIjGT8Yt65y3CWYw"

DOWNLOAD_URL = f"{BASE_URL}/uploads/external"

DOWNLOAD_PAYLOAD = {
    "url": "https://pixeldrain.dev/api/file/Qx58sTgA?download",
    "scope": "private"
}

HEADERS = {
    "Authorization": f"Bearer {TOKEN}"
}

download_result = {}


def start_download():

    try:
        response = requests.post(
            DOWNLOAD_URL,
            json=DOWNLOAD_PAYLOAD,
            headers=HEADERS,
            timeout=3600
        )

        download_result["status"] = response.status_code
        download_result["body"] = response.text

    except Exception as error:
        download_result["error"] = str(error)


# Start external download in background thread
download_thread = threading.Thread(
    target=start_download,
    daemon=True
)

print("Starting external download...")
download_thread.start()

# Check API responsiveness
print("\nChecking API responsiveness...\n")

for i in range(30):

    started = time.perf_counter()

    try:
        response = requests.get(
            f"{BASE_URL}/openapi.json",
            timeout=5
        )

        elapsed = time.perf_counter() - started

        print(
            f"Request {i + 1}: "
            f"Status={response.status_code}, "
            f"Time={elapsed:.3f}s"
        )

    except Exception as error:
        print(f"Request {i + 1}: FAILED - {error}")

    time.sleep(2)

print("\nDownload status:")

if download_thread.is_alive():
    print("Download is still running.")
else:
    print(download_result)
