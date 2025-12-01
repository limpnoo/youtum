from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

API_KEY = "AIzaSyAgkD9Z7OHSx24pbqd0CakBeBRCdz3A-Gs"  # <- 여기에 본인 키

try:
    yt = build("youtube", "v3", developerKey=API_KEY)

    # 1) 가장 단순한 검색 (필터 없음)
    r = yt.search().list(part="snippet", q="music", maxResults=1).execute()
    print("[OK] search.list items:", len(r.get("items", [])))
    if r.get("items"):
        print("first title:", r["items"][0]["snippet"]["title"])

    # 2) 단일 영상 상세 조회
    v = yt.videos().list(part="statistics,snippet,contentDetails", id="dQw4w9WgXcQ").execute()
    print("[OK] videos.list title:", v["items"][0]["snippet"]["title"])
    print("[OK] viewCount:", v["items"][0]["statistics"].get("viewCount"))

except HttpError as e:
    print("[HTTP ERROR]")
    print(e)
except Exception as e:
    print("[OTHER ERROR]")
    print(type(e).__name__, e)
