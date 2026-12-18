
import requests
from pathlib import Path

BASE_URL = "http://127.0.0.1:8000"
TOKEN = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiIxOTIwNDA0MC1hYTcyLTRlODgtYTMwYS0wZjJiYjgwM2I0ZGIiLCJ0eXBlIjoiYWNjZXNzIiwianRpIjoiWllRdnV4S1dtdWRYaU5BNmNsOEtLbi1FaGMxRE53Z195M19pWk1aUXJqQSIsImlhdCI6MTc5NzMzMzM4OSwiZXhwIjoxNzk3MzM2OTg5fQ.b6yv2GrOOI48_tiktBA5CZRACpJ_qUo1rU1FTxf3318"

MOVIE = Path(r"C:\Users\hsuth\Videos\8be71f78ac0d494896eeff96f97f11a5_The Weeknd ft. Future - Double Fantasy (Official Music Video).mp4")
CHUNK_SIZE = 10 * 1024 * 1024

headers = {
    "Authorization": f"Bearer {TOKEN}"
}

# STEP 1: Initialize
response = requests.post(
    f"{BASE_URL}/uploads/init",
    headers=headers,
    json={
        "filename": MOVIE.name,
        "total_size": MOVIE.stat().st_size,
        "mime_type": "video/x-matroska",
        "parent_id": None,
        "scope": "private"
    }
)
response.raise_for_status()

data = response.json()
upload_id = data["upload_id"]
chunk_size = data["chunk_size"]

print("Upload initialized:", upload_id)

# STEP 2: Upload chunks
with MOVIE.open("rb") as movie:
    index = 0

    while True:
        chunk_data = movie.read(chunk_size)

        if not chunk_data:
            break

        result = requests.put(
            f"{BASE_URL}/uploads/{upload_id}/chunks/{index}",
            headers=headers,
            files={
                "chunk": (
                    MOVIE.name,
                    chunk_data,
                    "application/octet-stream"
                )
            }
        )

        if not result.ok:
            print("\nUPLOAD FAILED")
            print("Status:", result.status_code)
            print("Response:", result.text)
            print("Chunk index:", index)
            break

        print(f"Uploaded chunk {index}")
        index += 1

# STEP 3: Complete
response = requests.post(
    f"{BASE_URL}/uploads/{upload_id}/complete",
    headers=headers,
    timeout=300
)

print("\nCOMPLETE STATUS:", response.status_code)
print("COMPLETE RESPONSE:", response.text)

print("Upload completed!")
print("STATUS:", response.status_code)
print("RESPONSE:", response.text)

if response.ok:
    print("UPLOAD COMPLETED SUCCESSFULLY!")
    print(response.json())
else:
    print("UPLOAD FINALIZATION FAILED!")