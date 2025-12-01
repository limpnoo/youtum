import os, re, math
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
# 인도권 언어/스크립트(힌디어·벵골어·타밀·텔루구·말라얄람·마라티·칸나다·펀자브·구자라티·오디아)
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

# 키즈/애니/게임 키워드(한·영)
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

# 지식/정보 전용 카테고리 & 키워드
# (YouTube categoryId: 27 Education, 28 Science & Technology, 26 Howto & Style, 25 News & Politics)
KNOWLEDGE_CATEGORIES = {"27", "28", "26", "25"}
KNOWLEDGE_WORDS = [
    "how to","tutorial","guide","explained","explain","analysis","documentary",
    "lecture","course","why","what is","tips","tricks","정보","과학","기술","해설",
    "설명","분석","가이드","강의","강좌","다큐","노하우","팁"
]
def is_knowledge_item(item) -> bool:
    title = (item.get("title") or "")
    desc  = (item.get("description") or "")
    cat   = str(item.get("categoryId") or "")
    blob = f"{title}\n{desc}".lower()
    if cat in KNOWLEDGE_CATEGORIES: return True
    if any(w in blob for w in KNOWLEDGE_WORDS): return True
    return False

# ---------- UI ----------
st.set_page_config(page_title="YouTube Shorts Finder", page_icon="🎬", layout="wide")
st.title("🎬 유튜브 쇼츠 인기 영상 검색기")
st.caption("인도 주변국/키즈/애니/게임 차단 · 지식/정보 전용 모드 · 100/500/1000만 · 0개면 자동 완화 · #shorts 강제검색 · 진단표시")

with st.sidebar:
    st.header("설정")
    api_key = st.text_input("YouTube API 키", value=os.environ.get("YOUTUBE_API_KEY",""), type="password")
    period_days = st.selectbox("조회 기간(업로드 후)", [3,7,14], index=2)
    korean_only = st.checkbox("한국어만 검색/표시", value=False)
    st.markdown("힌디어/인도권 스크립트는 기본 제외됩니다.")
    keyword = st.text_input("검색 키워드(선택)", value="")
    region = st.selectbox("검색 지역(선택, search 전용)", ["제한 없음","KR (대한민국)","US (미국)","JP (일본)","GB (영국)","VN (베트남)","ID (인도네시아)"], index=0)
    pages = st.slider("검색 페이지 수", 1, 10, 8)
    blocked = st.text_area("차단할 채널(쉼표 구분)", placeholder="예: 채널명1, UCxxxxxx, 채널명2")

    # 인도 주변국 기본 제외
    country_choices = ["IN","PK","BD","NP","BT","LK","MM","MV"]
    exclude_countries = st.multiselect("제외할 채널 국가(ISO2)", country_choices, default=country_choices)

    # 카테고리/콘텐츠 차단
    block_kids = st.checkbox("키즈 영상 차단", value=True)
    block_anime = st.checkbox("애니메이션/만화 차단", value=True)
    block_gaming = st.checkbox("게임 영상 차단", value=True)

    # 지식/정보 전용
    knowledge_only = st.checkbox("지식/정보 영상만 보기", value=False)

    run = st.button("🔍 검색 시작")

# ---------- API ----------
def yt(api_key: str): return build("youtube","v3",developerKey=api_key)

def effective_query(q:str)->str:
    q=q.strip()
    return q if q else "#shorts OR #short"

# --- search.list (최근 업로드 중심) ---
def search_candidates(ytc, published_after: str, q: str, korean_only: bool, region_code: str|None, pages: int,
                      order: str="viewCount", use_duration_short: bool=True):
    results=[]; token=None
    for _ in range(pages):
        params={"part":"snippet","type":"video","publishedAfter":published_after,
                "order":order,"maxResults":50,"q":effective_query(q)}
        if use_duration_short: params["videoDuration"]="short"
        if korean_only: params["relevanceLanguage"]="ko"
        if region_code: params["regionCode"]=region_code
        if token: params["pageToken"]=token
        r=ytc.search().list(**params).execute()
        for it in r.get("items",[]):
            sn=it["snippet"]
            results.append({
                "id":it["id"]["videoId"], "title":sn.get("title",""), "description":sn.get("description",""),
                "channelId":sn.get("channelId"), "channelTitle":sn.get("channelTitle",""),
                "publishedAt":sn.get("publishedAt"),
                "thumb":(sn.get("thumbnails",{}).get("medium",{}) or sn.get("thumbnails",{}).get("default",{})).get("url")
            })
        token=r.get("nextPageToken")
        if not token: break
    return results

# --- 인기 차트(지역별) ---
def most_popular_candidates(ytc, regions, pages_per_region=1):
    results=[]
    for rc in regions:
        token=None
        for _ in range(pages_per_region):
            r=ytc.videos().list(part="snippet,contentDetails,statistics",
                                chart="mostPopular",regionCode=rc,maxResults=50).execute()
            for it in r.get("items",[]):
                sn=it["snippet"]; cd=it["contentDetails"]; stt=it.get("statistics",{})
                results.append({
                    "id":it["id"], "title":sn.get("title",""), "description":sn.get("description",""),
                    "channelId":sn.get("channelId"), "channelTitle":sn.get("channelTitle",""),
                    "publishedAt":sn.get("publishedAt"),
                    "thumb":(sn.get("thumbnails",{}).get("medium",{}) or sn.get("thumbnails",{}).get("default",{})).get("url"),
                    "duration":cd.get("duration",""),
                    "viewCount":int(stt.get("viewCount","0")) if stt.get("viewCount") else 0,
                    "defaultLanguage":sn.get("defaultLanguage"),
                    "defaultAudioLanguage":sn.get("defaultAudioLanguage"),
                    "categoryId": None, "madeForKids": None,
                })
            token=r.get("nextPageToken")
            if not token: break
    return results

# --- 상세 수집: categoryId + madeForKids + duration/뷰/언어 ---
def hydrate_details(ytc, ids):
    out=[]
    for i in range(0,len(ids),50):
        r=ytc.videos().list(
            part="snippet,statistics,contentDetails,status",
            id=",".join(ids[i:i+50]),
            fields="items(id,snippet(categoryId,channelId,channelTitle,defaultLanguage,defaultAudioLanguage,publishedAt,title,description,thumbnails),statistics(viewCount),contentDetails(duration),status(madeForKids))"
        ).execute()
        for it in r.get("items",[]):
            sn=it["snippet"]; stt=it.get("statistics",{}); cd=it["contentDetails"]; stt2=it.get("status",{})
            out.append({
                "id":it["id"], "title":sn.get("title",""), "description":sn.get("description",""),
                "channelId":sn.get("channelId"), "channelTitle":sn.get("channelTitle",""),
                "publishedAt":sn.get("publishedAt"),
                "thumb":(sn.get("thumbnails",{}).get("medium",{}) or sn.get("thumbnails",{}).get("default",{})).get("url"),
                "viewCount":int(stt.get("viewCount","0")) if stt.get("viewCount") else 0,
                "duration":cd.get("duration",""),
                "defaultLanguage":sn.get("defaultLanguage"),
                "defaultAudioLanguage":sn.get("defaultAudioLanguage"),
                "categoryId":sn.get("categoryId"),
                "madeForKids": stt2.get("madeForKids"),
            })
    return out

# --- 채널 국가 붙이기 ---
def hydrate_channel_country(ytc, items):
    ids = list({it["channelId"] for it in items if it.get("channelId")})
    mapping={}
    for i in range(0,len(ids),50):
        r = ytc.channels().list(
            part="snippet",
            id=",".join(ids[i:i+50]),
            fields="items(id,snippet(country))"
        ).execute()
        for it in r.get("items",[]):
            mapping[it["id"]] = (it.get("snippet",{}) or {}).get("country")
    for it in items:
        it["channelCountry"] = mapping.get(it.get("channelId"))
    return items

# --- 언어/스크립트 & 한국어 옵션 ---
def exclude_lang_or_indic(item, korean_only: bool) -> bool:
    langs=set()
    for k in ("defaultLanguage","defaultAudioLanguage"):
        v=item.get(k)
        if isinstance(v,str): langs.add(v.lower())
    d=detect_lang(f"{item.get('title','')} {item.get('description','')}")
    if d!="unknown": langs.add(d.lower())
    if any(l.startswith(INDIC_LANG_PREFIXES) for l in langs): return True
    if contains_indic_script(f"{item.get('title','')} {item.get('description','')}"): return True
    if korean_only and not any(l.startswith("ko") for l in langs): return True
    return False

# --- 키즈/애니/게임 차단 ---
def is_kids_anime_gaming(item, block_kids:bool, block_anime:bool, block_gaming:bool) -> bool:
    title = (item.get("title") or "")
    desc  = (item.get("description") or "")
    cat   = str(item.get("categoryId") or "")
    made4 = item.get("madeForKids")

    if block_kids and (made4 is True): return True
    if block_gaming and cat == "20": return True         # Gaming
    if block_anime and cat == "1": return True           # Film & Animation

    blob = f"{title}\n{desc}".lower()
    if block_kids and has_any(KIDS_WORDS, blob):   return True
    if block_anime and has_any(ANIME_WORDS, blob): return True
    if block_gaming and has_any(GAME_WORDS, blob): return True
    return False

# --- 최종 필터 ---
def filter_stage(items, max_secs:int, min_views:int, days:int, korean_only:bool, blocked_list,
                 exclude_countries:list[str], block_kids:bool, block_anime:bool, block_gaming:bool,
                 knowledge_only: bool):
    keep=[]
    after=datetime.now(timezone.utc)-timedelta(days=days)
    for it in items:
        # 채널 국가 필터
        if (it.get("channelCountry") or "") in exclude_countries:
            continue
        # 길이/조회수/기간
        sec=iso8601_to_seconds(it.get("duration",""))
        if sec>max_secs: continue
        if it.get("viewCount",0)<min_views: continue
        try:
            dt=datetime.fromisoformat(it.get("publishedAt","").replace("Z","+00:00"))
            if dt.tzinfo is None: dt=dt.replace(tzinfo=timezone.utc)
            if dt<after: continue
        except:
            continue
        # 언어·스크립트 / 키즈·애니·게임
        if exclude_lang_or_indic(it,korean_only): continue
        if is_kids_anime_gaming(it, block_kids, block_anime, block_gaming): continue
        # 지식 전용
        if knowledge_only and not is_knowledge_item(it): continue
        # 사용자 차단 채널
        name=(it.get("channelTitle") or "").lower().strip()
        cid=(it.get("channelId") or "").lower().strip()
        skip=False
        for raw in blocked_list:
            t=raw.lower().strip()
            if not t: continue
            if t==cid or t in name:
                skip=True
                break
        if skip: continue

        keep.append(it)
    keep.sort(key=lambda x:x.get("viewCount",0), reverse=True)
    return keep

# ---------- run ----------
if run:
    if not api_key:
        st.error("API 키를 입력하세요!"); st.stop()

    ytc=yt(api_key)
    region_code={"KR":"KR","US":"US","JP":"JP","GB":"GB","VN":"VN","ID":"ID"}.get(region[:2])
    st.info("🔎 검색 중… 잠시만 기다려주세요.")

    # 검색 단계 A
    pub_after=rfc3339_utc(int(period_days))
    a1=search_candidates(ytc,pub_after,keyword,korean_only,region_code,pages,"viewCount",True);  st.markdown(f"**진단A-1 후보(viewCount+short):** {len(a1)}개")
    a2=search_candidates(ytc,pub_after,keyword,korean_only,region_code,pages,"date",True) if not a1 else []
    if not a1: st.markdown(f"**진단A-2 후보(date+short):** {len(a2)}개")
    a3=search_candidates(ytc,pub_after,keyword,korean_only,region_code,pages,"date",False) if not a1 and not a2 else []
    if not a1 and not a2: st.markdown(f"**진단A-3 후보(date only):** {len(a3)}개")
    a_all=a1 or a2 or a3

    details = hydrate_details(ytc,[c["id"] for c in a_all]) if a_all else []

    # 검색 단계 B (mostPopular 대체)
    if not details:
        base_regions=["US","KR","JP","GB","BR","DE","FR","VN","ID","MX"]
        regions=[region_code] if region_code else base_regions
        details=most_popular_candidates(ytc,regions,1)
        st.markdown(f"**진단B-인기 후보(mostPopular):** {len(details)}개")
        details = hydrate_details(ytc, [d["id"] for d in details])

    if not details:
        st.warning("후보가 없습니다. 지역='제한 없음', 기간=14일, 페이지=10으로 시도해보세요.")
        st.stop()

    # 채널 국가 붙이기
    details = hydrate_channel_country(ytc, details)
    blocked_list=[x for x in (blocked.split(",") if blocked else [])]

    # 표시 섹션
    def show_bucket(min_views,label,days,max_secs):
        first=filter_stage(details,max_secs=max_secs,min_views=min_views,days=days,
                           korean_only=korean_only,blocked_list=blocked_list,
                           exclude_countries=exclude_countries,
                           block_kids=block_kids, block_anime=block_anime, block_gaming=block_gaming,
                           knowledge_only=knowledge_only)
        if not first:
            second=filter_stage(details,max_secs=75,min_views=min_views,days=max(30,days),
                                korean_only=korean_only,blocked_list=blocked_list,
                                exclude_countries=exclude_countries,
                                block_kids=block_kids, block_anime=block_anime, block_gaming=block_gaming,
                                knowledge_only=knowledge_only)
            st.subheader(f"📊 {label} ({len(second)}개) — 자동완화 적용")
            results=second
        else:
            st.subheader(f"📊 {label} ({len(first)}개)")
            results=first
        if not results:
            st.write("결과 없음")
        else:
            cols_per_row=2
            rows=math.ceil(len(results)/cols_per_row)
            for i in range(rows):
                cols=st.columns(cols_per_row)
                for j in range(cols_per_row):
                    k=i*cols_per_row+j
                    if k>=len(results): break
                    r=results[k]
                    if r.get("thumb"): cols[j].image(r["thumb"], use_container_width=True)
                    url=f"https://www.youtube.com/shorts/{r['id']}"
                    cc=r.get("channelCountry") or "?"
                    cols[j].markdown(f"**[{r['title']}]({url})**")
                    cols[j].write(f"채널: {r['channelTitle']} (국가 {cc}) · 조회수: {human_int(r.get('viewCount',0))}")
                    cols[j].write(f"업로드: {r.get('publishedAt','?')} · 길이: {iso8601_to_seconds(r.get('duration',''))}초")

    show_bucket(1_000_000, "100만 이상", int(period_days), 60)
    show_bucket(5_000_000, "500만 이상", int(period_days), 60)
    show_bucket(10_000_000, "1000만 이상", int(period_days), 60)

else:
    st.write("사이드바에서 설정 후 **검색 시작**을 눌러주세요.")
