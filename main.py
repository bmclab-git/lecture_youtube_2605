import os
import re
from collections import Counter
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from dotenv import load_dotenv

load_dotenv()

BASE_DIR = Path(__file__).parent
app = FastAPI(title="유튜브 댓글 트렌드 분석기")

# ─── Stopwords ────────────────────────────────────────────────────────────────
STOPWORDS = {
    # Korean particles / common fillers
    "이", "가", "은", "는", "을", "를", "의", "에", "로", "으로", "와", "과", "도", "만",
    "에서", "그", "저", "있", "없", "하", "이다", "입니다", "합니다", "했", "한다", "하는",
    "있는", "없는", "더", "수", "것", "들", "때", "그리고", "하지만", "그런데", "또", "위해",
    "대한", "우리", "나", "너", "정말", "진짜", "너무", "되", "안", "못", "제", "저는",
    "이게", "그게", "ㅠ", "ㅜ", "ㅋ", "ㄷ", "ㄱ",
    # English
    "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "could", "should",
    "i", "me", "my", "we", "our", "you", "your", "he", "him", "his", "she", "her",
    "it", "its", "they", "them", "their", "this", "that", "these", "those",
    "what", "which", "who", "when", "where", "why", "how", "all", "some", "any",
    "no", "not", "only", "so", "than", "too", "very", "just", "but", "or",
    "and", "if", "in", "on", "at", "to", "for", "of", "with", "by", "from",
    "up", "about", "as", "into", "then", "here", "there", "also", "like",
    "get", "got", "go", "can", "im", "its", "its", "dont", "cant", "wont",
}

# ─── Sentiment keyword sets ───────────────────────────────────────────────────
POSITIVE_WORDS = {
    # Korean
    "대박", "최고", "좋아", "좋은", "좋다", "굿", "완벽", "훌륭", "멋있", "멋진", "멋지다",
    "사랑", "행복", "기쁘", "재미", "재밌", "웃음", "웃겨", "신기", "감사", "고마워",
    "감동", "아름답", "예쁘", "귀엽", "천재", "짱", "레전드", "최애", "신남", "꿀잼",
    "ㅋㅋ", "ㅎㅎ", "👍", "❤", "😊", "😍", "🔥",
    # English
    "love", "great", "awesome", "amazing", "excellent", "fantastic", "wonderful",
    "good", "nice", "beautiful", "perfect", "best", "brilliant", "outstanding",
    "incredible", "superb", "happy", "joy", "fun", "enjoy", "recommend",
    "helpful", "useful", "interesting", "impressive", "thank", "thanks",
    "grateful", "appreciate", "wow", "lol", "omg",
}

NEGATIVE_WORDS = {
    # Korean
    "노잼", "별로", "실망", "최악", "싫어", "싫다", "나쁘", "나쁜", "불만", "화나",
    "짜증", "슬프", "무섭", "지루", "실패", "망했", "쓰레기", "역겨", "구리다",
    "그저그래", "ㅠㅠ", "ㅜㅜ", "👎", "😠", "😢",
    # English
    "hate", "terrible", "awful", "worst", "bad", "boring", "disappointing",
    "poor", "horrible", "disgusting", "waste", "trash", "useless", "stupid",
    "dumb", "annoying", "frustrating", "sad", "ugly", "fail", "sucks", "suck",
    "dislike", "skip", "cringe",
}


# ─── Helpers ──────────────────────────────────────────────────────────────────

def extract_video_id(url: str) -> Optional[str]:
    patterns = [
        r'(?:youtube\.com/watch\?(?:.*&)?v=)([a-zA-Z0-9_-]{11})',
        r'youtu\.be/([a-zA-Z0-9_-]{11})',
        r'youtube\.com/embed/([a-zA-Z0-9_-]{11})',
        r'youtube\.com/shorts/([a-zA-Z0-9_-]{11})',
        r'youtube\.com/v/([a-zA-Z0-9_-]{11})',
    ]
    for pattern in patterns:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return None


def analyze_sentiment(text: str) -> str:
    pos = 0
    neg = 0
    # Substring match covers multi-char emoji and partial Korean stems
    for kw in POSITIVE_WORDS:
        if kw in text:
            pos += 1
    for kw in NEGATIVE_WORDS:
        if kw in text:
            neg += 1
    if pos > neg:
        return "positive"
    if neg > pos:
        return "negative"
    return "neutral"


def extract_keywords(comments: list[str]) -> list[dict]:
    all_words: list[str] = []
    for comment in comments:
        # Keep Korean (2+ chars) and English (3+ chars) words; lowercase
        ko_words = re.findall(r'[가-힣]{2,}', comment)
        en_words = re.findall(r'[a-zA-Z]{3,}', comment.lower())
        for word in ko_words + en_words:
            if word not in STOPWORDS:
                all_words.append(word)
    top10 = Counter(all_words).most_common(10)
    return [{"word": w, "count": c} for w, c in top10]


# ─── API Models ───────────────────────────────────────────────────────────────

class AnalyzeRequest(BaseModel):
    youtube_url: str


# ─── Routes ───────────────────────────────────────────────────────────────────

@app.get("/")
async def index():
    return FileResponse(BASE_DIR / "templates" / "index.html")


@app.post("/api/analyze")
async def analyze(req: AnalyzeRequest):
    video_id = extract_video_id(req.youtube_url)
    if not video_id:
        raise HTTPException(status_code=400, detail="올바르지 않은 유튜브 URL 형식입니다.")

    api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(
            status_code=500,
            detail="YouTube API 키가 설정되지 않았습니다. 환경변수 YOUTUBE_API_KEY를 설정해주세요."
        )

    try:
        youtube = build("youtube", "v3", developerKey=api_key)

        # ── Video metadata ────────────────────────────────────────────────────
        video_resp = youtube.videos().list(part="snippet", id=video_id).execute()
        if not video_resp.get("items"):
            raise HTTPException(status_code=404, detail="해당 영상을 찾을 수 없습니다.")

        snippet = video_resp["items"][0]["snippet"]
        video_info = {
            "title": snippet.get("title", ""),
            "thumbnail": snippet.get("thumbnails", {}).get("medium", {}).get("url", ""),
            "channel": snippet.get("channelTitle", ""),
        }

        # ── Comments ──────────────────────────────────────────────────────────
        comments: list[str] = []
        try:
            comment_resp = youtube.commentThreads().list(
                part="snippet",
                videoId=video_id,
                maxResults=100,
                order="relevance",
                textFormat="plainText",
            ).execute()
            for item in comment_resp.get("items", []):
                text = item["snippet"]["topLevelComment"]["snippet"]["textDisplay"]
                comments.append(text)
        except HttpError as e:
            if e.status_code == 403:
                raise HTTPException(
                    status_code=403,
                    detail="이 영상의 댓글은 비활성화되어 있거나 접근이 차단되어 있습니다."
                )
            raise

        if not comments:
            raise HTTPException(status_code=404, detail="분석할 댓글이 없습니다.")

        # ── Analysis ──────────────────────────────────────────────────────────
        keywords = extract_keywords(comments)

        counts = {"positive": 0, "negative": 0, "neutral": 0}
        for c in comments:
            counts[analyze_sentiment(c)] += 1

        total = len(comments)
        sentiment = {k: round(v / total * 100, 1) for k, v in counts.items()}

        return {
            "keywords": keywords,
            "sentiment": sentiment,
            "video_info": video_info,
            "total_comments": total,
        }

    except HttpError as e:
        if e.status_code == 400:
            raise HTTPException(status_code=400, detail="잘못된 API 요청입니다. API 키를 확인해주세요.")
        if e.status_code == 403:
            raise HTTPException(status_code=403, detail="API 키 할당량이 초과되었거나 권한이 없습니다.")
        raise HTTPException(status_code=500, detail=f"YouTube API 오류: {e.reason}")


@app.get("/api/trending")
async def trending_analysis(region: str = "KR", max_videos: int = 20):
    api_key = os.getenv("YOUTUBE_API_KEY", "").strip()
    if not api_key:
        raise HTTPException(status_code=500, detail="YouTube API 키가 설정되지 않았습니다.")

    try:
        youtube = build("youtube", "v3", developerKey=api_key)

        pop_resp = youtube.videos().list(
            part="snippet",
            chart="mostPopular",
            regionCode=region,
            maxResults=max_videos,
        ).execute()

        video_list = []
        for item in pop_resp.get("items", []):
            sn = item["snippet"]
            video_list.append({
                "id":        item["id"],
                "title":     sn.get("title", ""),
                "channel":   sn.get("channelTitle", ""),
                "thumbnail": sn.get("thumbnails", {}).get("medium", {}).get("url", ""),
            })

        results = []
        for vid in video_list:
            comments: list[str] = []
            try:
                cr = youtube.commentThreads().list(
                    part="snippet",
                    videoId=vid["id"],
                    maxResults=100,
                    order="relevance",
                    textFormat="plainText",
                ).execute()
                for item in cr.get("items", []):
                    text = item["snippet"]["topLevelComment"]["snippet"]["textDisplay"]
                    comments.append(text)
            except HttpError as e:
                if e.status_code == 403:
                    results.append({**vid, "status": "disabled"})
                    continue
                raise

            if not comments:
                results.append({**vid, "status": "no_comments"})
                continue

            kw = extract_keywords(comments)
            counts = {"positive": 0, "negative": 0, "neutral": 0}
            for c in comments:
                counts[analyze_sentiment(c)] += 1
            total = len(comments)
            sent = {k: round(cnt / total * 100, 1) for k, cnt in counts.items()}

            results.append({
                **vid,
                "status":         "ok",
                "keywords":       kw[:5],
                "sentiment":      sent,
                "total_comments": total,
            })

        ok = [r for r in results if r["status"] == "ok"]

        if ok:
            n = len(ok)
            avg_sent = {
                "positive": round(sum(r["sentiment"]["positive"] for r in ok) / n, 1),
                "negative": round(sum(r["sentiment"]["negative"] for r in ok) / n, 1),
                "neutral":  round(sum(r["sentiment"]["neutral"]  for r in ok) / n, 1),
            }
            combined = Counter()
            for r in ok:
                for k in r["keywords"]:
                    combined[k["word"]] += k["count"]
            top_kw = [{"word": w, "count": c} for w, c in combined.most_common(10)]
        else:
            avg_sent = {"positive": 0, "negative": 0, "neutral": 0}
            top_kw = []

        return {
            "region":  region,
            "summary": {
                "total":         len(video_list),
                "analyzed":      len(ok),
                "skipped":       len(video_list) - len(ok),
                "avg_sentiment": avg_sent,
                "top_keywords":  top_kw,
            },
            "videos": results,
        }

    except HttpError as e:
        raise HTTPException(status_code=500, detail=f"YouTube API 오류: {e.reason}")
