import os, re
from datetime import datetime, timedelta, timezone
import streamlit as st
from googleapiclient.discovery import build

# ---------- utils ----------
def iso8601_to_seconds(dur: str) -> int:
    if not isinstance(dur, str): return 10**9
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", dur)
    if not m: return 10**9
    h = int(m.group(1) or 0); m_ = int(m.group(2) or 0); s = int(m.group(3) or 0)
    return h*3600 + m_*60 + s

try:
    from langdetect import detect, DetectorFactory
    DetectorFactory.seed = 0
    def detect_lang(text: str) -> str:
        try: return detect(text) if text.strip() else "unknown"
        except: return "unknown"
except:
    def detect_lang(text: str) -> str: return "unknown"

def human_int(n:int)->str: return f"{n:,}"
def rfc3339_utc(days:int)->str:
    dt=(datetime.now(timezone.utc)-timedelta(days=days))
    return dt.replace(microsecond=0).isoformat().replace("+00:00","Z")

# ---------- heuristics ----------
INDIC_LANG_PREFIXES = ("hi","bn","ta","te","ml","mr","kn","pa","gu","or")
INDIC_SCRIPTS = [
    (0x0900, 0x097F), (0x0980, 0x09FF), (0x0A00, 0x0A7F),
    (0x0A80, 0x0AFF), (0x0B00, 0x0B7F), (0x0B80, 0x0BFF),
    (0x0C00, 0x0C7F), (0x0C80, 0x0CFF), (0x0D00, 0x0D7F),
]
def contains_indic_script(text:str)->bool:
    for ch in text:
        cp = ord(ch)
        for a,b in INDIC_SCRIPTS:
            if a <= cp <= b: return True
    return False

KIDS_WORDS = [
    "kids","kid","nursery","baby","children","child","toddlers","toy","toys",
    "song for kids","cartoon for kids","learn colors","learn numbers",
    "동요","키즈","유아","아기","장난감","키즈송","율동","핑크퐁","꼬마","아동","초등"
]
ANIME_WORDS = [
    "anime","animation","cartoon","cartoons","manga",
    "애니","애니메이션","카툰","만화","만화영화","도라에몽","짱구","크레용신짱"
]
GAME_WORDS = [
    "game","gaming","games","gamer","lets play","walkthrough","speedrun","playthrough",
    "roblox","minecraft","fortnite","pubg","valorant","lol","league of legends","genshin",
    "게임","겜","플레이","공략","실황","배그","발로란트","마인크래프트","롤","원신","로블록스"
]
def has_any(words, text:str)->bool:
    t = (text or "").lower()
    return any(w in t for w in words)

# 카테고리 ID -> 이름 매핑
CATEGORY_NAMES = {
    "1": "Film & Animation", "2": "Autos & Vehicles", "10": "Music",
    "15": "Pets & Animals", "17": "Sports", "18": "Short Movies",
    "19": "Travel & Events", "20": "Gaming", "21": "Videoblogging",
    "22": "People & Blogs", "23": "Comedy", "24": "Entertainment",
    "25": "News & Politics", "26": "Howto & Style", "27": "Education",
    "28": "Science & Technology", "29": "Nonprofits & Activism",
    "30": "Movies", "31": "Anime/Animation", "32": "Action/Adventure",
    "33": "Classics", "34": "Documentary", "35": "Drama",
    "36": "Family", "37": "Foreign", "38": "Horror", "39": "Sci-Fi/Fantasy",
    "40": "Thriller", "41": "Shorts", "42": "Shows", "43": "Trailers"
}

# ---------- UI ----------
st.set_page_config(page_title="YouTube Shorts Ranking", page_icon="🏆", layout="wide")
st.title("🏆 유튜브 쇼츠 인기 랭킹 TOP 100")
st.caption("기간별 조회수 상위 100개 순위 표시")

with st.sidebar:
    st.header("설정")
    api_key = st.text_input("YouTube API 키", value=os.environ.get("YOUTUBE_API_KEY",""), type="password")
    period_days = st.selectbox("조회 기간(업로드 후)", [3,7,14,30], index=2)
    korean_only = st.checkbox("한국어만 검색/표시", value=False)
    keyword = st.text_input("검색 키워드(선택)", value="")
    region = st.selectbox("검색 지역", ["KR (대한민국)","US (미국)","JP (일본)","GB (영국)","VN (베트남)","ID (인도네시아)"], index=0)
    pages = st.slider("검색 페이지 수", 1, 10, 5)
    blocked = st.text_area("차단할 채널(쉼표 구분)", value="CuRe 구래, Cadel and Mia", placeholder="예: 채널명1, UCxxxxxx, 채널명2")

    country_choices = ["IN","PK","BD","NP","BT","LK","MM","MV"]
    exclude_countries = st.multiselect("제외할 채널 국가(ISO2)", country_choices, default=country_choices)

    block_kids = st.checkbox("키즈 영상 차단", value=True)
    block_anime = st.checkbox("애니메이션/만화 차단", value=True)
    block_gaming = st.checkbox("게임 영상 차단", value=True)

    run = st.button("🔍 검색 시작")

# ---------- API ----------
def yt(api_key: str): return build("youtube","v3",developerKey=api_key)

def effective_query(q:str)->str:
    q=q.strip()
    return q if q else "#shorts"

def search_and_hydrate(ytc, published_after: str, q: str, korean_only: bool, region_code: str, pages: int):
    video_ids = []
    token = None
    
    for _ in range(pages):
        params = {
            "part": "id",
            "type": "video",
            "publishedAfter": published_after,
            "order": "viewCount",
            "maxResults": 50,
            "q": effective_query(q),
            "videoDuration": "short"
        }
        if korean_only: params["relevanceLanguage"] = "ko"
        if region_code: params["regionCode"] = region_code
        if token: params["pageToken"] = token
        
        r = ytc.search().list(**params).execute()
        video_ids.extend([it["id"]["videoId"] for it in r.get("items", [])])
        token = r.get("nextPageToken")
        if not token: break
    
    if not video_ids:
        return []
    
    results = []
    for i in range(0, len(video_ids), 50):
        batch_ids = video_ids[i:i+50]
        r = ytc.videos().list(
            part="snippet,statistics,contentDetails,status",
            id=",".join(batch_ids),
            fields="items(id,snippet(categoryId,channelId,channelTitle,defaultLanguage,defaultAudioLanguage,publishedAt,title,description,thumbnails),statistics(viewCount),contentDetails(duration),status(madeForKids))"
        ).execute()
        
        for it in r.get("items", []):
            sn = it["snippet"]
            stt = it.get("statistics", {})
            cd = it["contentDetails"]
            status = it.get("status", {})
            
            results.append({
                "id": it["id"],
                "title": sn.get("title", ""),
                "description": sn.get("description", ""),
                "channelId": sn.get("channelId"),
                "channelTitle": sn.get("channelTitle", ""),
                "publishedAt": sn.get("publishedAt"),
                "thumb": (sn.get("thumbnails", {}).get("medium", {}) or sn.get("thumbnails", {}).get("default", {})).get("url"),
                "viewCount": int(stt.get("viewCount", "0")) if stt.get("viewCount") else 0,
                "duration": cd.get("duration", ""),
                "defaultLanguage": sn.get("defaultLanguage"),
                "defaultAudioLanguage": sn.get("defaultAudioLanguage"),
                "categoryId": sn.get("categoryId"),
                "madeForKids": status.get("madeForKids"),
            })
    
    return results

def hydrate_channel_country(ytc, items):
    ids = list({it["channelId"] for it in items if it.get("channelId")})
    if not ids:
        return items
    
    mapping = {}
    for i in range(0, len(ids), 50):
        r = ytc.channels().list(
            part="snippet,statistics",
            id=",".join(ids[i:i+50]),
            fields="items(id,snippet(country),statistics(subscriberCount))"
        ).execute()
        for it in r.get("items", []):
            mapping[it["id"]] = {
                "country": (it.get("snippet", {}) or {}).get("country"),
                "subscriberCount": int(it.get("statistics", {}).get("subscriberCount", 0) or 0)
            }
    
    for it in items:
        channel_data = mapping.get(it.get("channelId"), {})
        it["channelCountry"] = channel_data.get("country")
        it["subscriberCount"] = channel_data.get("subscriberCount", 0)
    return items

def exclude_lang_or_indic(item, korean_only: bool) -> bool:
    langs = set()
    for k in ("defaultLanguage", "defaultAudioLanguage"):
        v = item.get(k)
        if isinstance(v, str): langs.add(v.lower())
    d = detect_lang(f"{item.get('title', '')} {item.get('description', '')}")
    if d != "unknown": langs.add(d.lower())
    if any(l.startswith(INDIC_LANG_PREFIXES) for l in langs): return True
    if contains_indic_script(f"{item.get('title', '')} {item.get('description', '')}"): return True
    if korean_only and not any(l.startswith("ko") for l in langs): return True
    return False

def is_kids_anime_gaming(item, block_kids: bool, block_anime: bool, block_gaming: bool) -> bool:
    title = (item.get("title") or "")
    desc = (item.get("description") or "")
    cat = str(item.get("categoryId") or "")
    made4 = item.get("madeForKids")

    if block_kids and (made4 is True): return True
    if block_gaming and cat == "20": return True
    if block_anime and cat == "1": return True

    blob = f"{title}\n{desc}".lower()
    if block_kids and has_any(KIDS_WORDS, blob): return True
    if block_anime and has_any(ANIME_WORDS, blob): return True
    if block_gaming and has_any(GAME_WORDS, blob): return True
    return False

def filter_and_rank(items, days: int, korean_only: bool, blocked_list,
                    exclude_countries: list[str], block_kids: bool, 
                    block_anime: bool, block_gaming: bool):
    keep = []
    after = datetime.now(timezone.utc) - timedelta(days=days)
    
    for it in items:
        # 채널 국가 필터
        if (it.get("channelCountry") or "") in exclude_countries:
            continue
        
        # Shorts 길이 확인 (60초 이하)
        sec = iso8601_to_seconds(it.get("duration", ""))
        if sec > 60:
            continue
        
        # 날짜 필터
        try:
            dt = datetime.fromisoformat(it.get("publishedAt", "").replace("Z", "+00:00"))
            if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
            if dt < after:
                continue
        except:
            continue
        
        # 언어/스크립트 필터
        if exclude_lang_or_indic(it, korean_only):
            continue
        
        # 콘텐츠 필터
        if is_kids_anime_gaming(it, block_kids, block_anime, block_gaming):
            continue
        
        # 차단 채널
        name = (it.get("channelTitle") or "").lower().strip()
        cid = (it.get("channelId") or "").lower().strip()
        skip = False
        for raw in blocked_list:
            t = raw.lower().strip()
            if not t: continue
            if t == cid or t in name:
                skip = True
                break
        if skip:
            continue

        keep.append(it)
    
    # 조회수 기준 내림차순 정렬
    keep.sort(key=lambda x: x.get("viewCount", 0), reverse=True)
    return keep[:100]  # 상위 100개만

# ---------- run ----------
if run:
    if not api_key:
        st.error("API 키를 입력하세요!")
        st.stop()

    ytc = yt(api_key)
    region_code = region[:2]
    
    with st.spinner("🔎 검색 중…"):
        pub_after = rfc3339_utc(int(period_days))
        
        details = search_and_hydrate(ytc, pub_after, keyword, korean_only, region_code, pages)
        
        st.info(f"📊 API 검색 결과: {len(details)}개 후보 발견")
        
        if not details:
            st.warning("후보가 없습니다. 키워드나 기간을 변경해보세요.")
            st.stop()
        
        details = hydrate_channel_country(ytc, details)
        blocked_list = [x for x in (blocked.split(",") if blocked else [])]
        
        # 필터링 및 랭킹
        ranked = filter_and_rank(details, int(period_days), korean_only, blocked_list,
                                exclude_countries, block_kids, block_anime, block_gaming)
    
    st.success(f"✅ TOP {len(ranked)}개 영상 (최근 {period_days}일 기준)")
    
    # 필터링 통계 표시
    filtered_count = len(details) - len(ranked)
    if filtered_count > 0:
        with st.expander("🔍 필터링 통계"):
            st.write(f"**총 검색 결과**: {len(details)}개")
            st.write(f"**필터링 제외**: {filtered_count}개")
            st.write(f"**최종 표시**: {len(ranked)}개")
            st.info("💡 **100개 미만인 이유**: 검색 페이지 수를 늘리거나, 필터(키즈/애니/게임 차단, 제외 국가 등)를 완화해보세요.")
    
    if not ranked:
        st.warning("필터링 후 결과가 없습니다. 필터 설정을 확인해주세요.")
        st.stop()
    
    # 테이블 헤더
    st.markdown("---")
    header_cols = st.columns([0.4, 1.5, 3, 1.3, 1.2, 1.2, 0.7, 1, 1])
    header_cols[0].markdown("**#**")
    header_cols[1].markdown("**Thumbnail**")
    header_cols[2].markdown("**Title**")
    header_cols[3].markdown("**Channel**")
    header_cols[4].markdown("**Subscribers**")
    header_cols[5].markdown("**Category**")
    header_cols[6].markdown("**Duration**")
    header_cols[7].markdown("**Views**")
    header_cols[8].markdown("**Upload Date**")
    st.markdown("---")
    
    # 각 영상을 한 줄씩 표시
    for idx, item in enumerate(ranked, 1):
        cols = st.columns([0.4, 1.5, 3, 1.3, 1.2, 1.2, 0.7, 1, 1])
        
        # 순위
        cols[0].markdown(f"**{idx}**")
        
        # 썸네일 (크게 표시)
        thumb = item.get('thumb')
        if thumb:
            cols[1].image(thumb, use_container_width=True)
        else:
            cols[1].write("N/A")
        
        # 제목 (링크)
        url = f"https://www.youtube.com/shorts/{item['id']}"
        title = item.get('title', 'No Title')
        cols[2].markdown(f"**[{title}]({url})**")
        
        # 채널명
        channel = item.get('channelTitle', 'Unknown')
        cols[3].write(channel)
        
        # 구독자수
        subscribers = item.get('subscriberCount', 0)
        if subscribers > 0:
            if subscribers >= 1_000_000:
                subs_display = f"{subscribers / 1_000_000:.1f}M"
            elif subscribers >= 1_000:
                subs_display = f"{subscribers / 1_000:.1f}K"
            else:
                subs_display = str(subscribers)
            cols[4].write(subs_display)
        else:
            cols[4].write("N/A")
        
        # 카테고리
        cat_id = item.get('categoryId', '?')
        category = CATEGORY_NAMES.get(cat_id, f"Unknown ({cat_id})")
        cols[5].write(category)
        
        # 길이
        duration = iso8601_to_seconds(item.get('duration', ''))
        cols[6].write(f"{duration}s")
        
        # 조회수
        views = human_int(item.get('viewCount', 0))
        cols[7].write(views)
        
        # 업로드 날짜
        upload_date = item.get('publishedAt', '')
        if upload_date:
            try:
                dt = datetime.fromisoformat(upload_date.replace("Z", "+00:00"))
                date_str = dt.strftime("%Y-%m-%d")
                cols[8].write(date_str)
            except:
                cols[8].write("N/A")
        else:
            cols[8].write("N/A")
        
        st.markdown("---")

else:
    st.write("사이드바에서 설정 후 **검색 시작**을 눌러주세요.")
    st.info("💡 기간 내 조회수가 가장 높은 Shorts 영상 100개를 순위별로 표시합니다.")