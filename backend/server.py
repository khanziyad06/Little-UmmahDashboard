"""Little Ummah – Content Studio backend (n8n-free).
All orchestration that used to live in n8n now runs here:
  • Content generation        -> Groq (llama-3.1-8b-instant)
  • Insights (channel stats)  -> YouTube Data API v3 (read-only API key)
  • Inbox (comments + AI)      -> YouTube comments + Groq classification/replies
  • Instagram                  -> Graph API (activates when FB_PAGE_TOKEN + IG_USER_ID are set)
Storage: MongoDB.  No OAuth required for reading; posting replies is deferred
(generated + copy-to-clipboard in the UI) until a channel token is available.
"""
import os
import json
import logging
from pathlib import Path
from datetime import datetime, timezone

import httpx
from fastapi import FastAPI, APIRouter, Request
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("little-ummah")

# ── Config ─────────────────────────────────────────────────────────
MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
YT_API_KEY = os.environ.get("YT_API_KEY", "")
YT_CHANNEL_ID = os.environ.get("YT_CHANNEL_ID", "")
FB_PAGE_TOKEN = os.environ.get("FB_PAGE_TOKEN", "")
IG_USER_ID = os.environ.get("IG_USER_ID", "")

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "llama-3.1-8b-instant"
YT_BASE = "https://www.googleapis.com/youtube/v3"
GRAPH_BASE = "https://graph.facebook.com/v21.0"

client = AsyncIOMotorClient(MONGO_URL)
db = client[DB_NAME]

app = FastAPI(title="Little Ummah Content Studio")
api = APIRouter(prefix="/api")

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean(doc: dict) -> dict:
    doc.pop("_id", None)
    return doc


# ── Groq helper ────────────────────────────────────────────────────
async def groq_chat(messages: list, temperature: float = 0.6, max_tokens: int = 1500) -> str:
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY is not configured")
    payload = {"model": GROQ_MODEL, "messages": messages,
               "temperature": temperature, "max_tokens": max_tokens}
    async with httpx.AsyncClient(timeout=60.0) as c:
        r = await c.post(GROQ_URL, headers={"Authorization": f"Bearer {GROQ_API_KEY}"}, json=payload)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


def extract_json(raw: str) -> dict:
    s = raw.find("{")
    e = raw.rfind("}")
    if s == -1 or e == -1:
        return {}
    chunk = raw[s:e + 1].replace("\n", " ").replace("\r", " ").replace("\t", " ")
    try:
        return json.loads(chunk)
    except Exception:
        return {}


# ── YouTube helpers (read-only, API key) ───────────────────────────
def uploads_playlist_id(channel_id: str) -> str:
    # The uploads playlist for any channel is "UU" + the channel id minus its "UC" prefix.
    return "UU" + channel_id[2:] if channel_id.startswith("UC") else channel_id


async def yt_get(client_http: httpx.AsyncClient, path: str, params: dict) -> dict:
    params = {**params, "key": YT_API_KEY}
    r = await client_http.get(f"{YT_BASE}/{path}", params=params)
    r.raise_for_status()
    return r.json()


async def yt_recent_videos(client_http: httpx.AsyncClient, limit: int = 12) -> list:
    pl = uploads_playlist_id(YT_CHANNEL_ID)
    data = await yt_get(client_http, "playlistItems",
                        {"part": "contentDetails,snippet", "playlistId": pl, "maxResults": limit})
    vids = []
    for it in data.get("items", []):
        cd = it.get("contentDetails", {})
        sn = it.get("snippet", {})
        if cd.get("videoId"):
            vids.append({
                "video_id": cd["videoId"],
                "title": sn.get("title", ""),
                "published_at": cd.get("videoPublishedAt") or sn.get("publishedAt"),
                "thumbnail": (sn.get("thumbnails", {}).get("medium", {}) or {}).get("url", ""),
            })
    return vids


# ── Instagram helpers (activate when token + id present) ───────────
def ig_enabled() -> bool:
    return bool(FB_PAGE_TOKEN and IG_USER_ID)


async def ig_media(client_http: httpx.AsyncClient, limit: int = 12) -> list:
    data = (await client_http.get(
        f"{GRAPH_BASE}/{IG_USER_ID}/media",
        params={"fields": "id,caption,timestamp,like_count,comments_count,permalink,media_type,thumbnail_url,media_url",
                "limit": limit, "access_token": FB_PAGE_TOKEN})).json()
    return data.get("data", [])


# ── Routes ─────────────────────────────────────────────────────────
@api.get("/")
async def root():
    return {"status": "ok", "service": "little-ummah",
            "youtube": bool(YT_API_KEY and YT_CHANNEL_ID),
            "instagram": ig_enabled(), "groq": bool(GROQ_API_KEY)}


# ---------- Content generation ----------
CONTENT_SYSTEM = (
    "You are the content strategist for Little Ummah, an Islamic kids animation channel on YouTube, "
    "Instagram, and Facebook. The channel creates cute Islamic animations, colourful cartoons, peaceful "
    "nasheeds, duas for children, and Islamic stories with morals. Audience: Muslim parents (especially "
    "mothers) with children aged 2-10 from India, Pakistan, UK, US and the Gulf. Tone: warm, loving, "
    "innocent, joyful and spiritually uplifting, never preachy. Use light Islamic phrases naturally "
    "(Alhamdulillah, MashaAllah, InshaaAllah, SubhanAllah) sparingly. Signature emojis: 🌙 🤍 🌸 🤲 ✨."
)


async def generate_package(topic: str, video_url: str = "") -> dict:
    user = (
        f"Create a COMPLETE content package for this topic: {topic}\n\n"
        "Return ONLY a single-line JSON object, no markdown, no code fences, every string on one line, "
        "with EXACTLY these keys: "
        '{"hook":"","video_concept":"","shot_list":"","script":"","thumbnail_idea":"",'
        '"best_time_to_post":"","youtube_title":"","youtube_description":"","youtube_tags":"",'
        '"instagram_caption":"","facebook_caption":""}\n'
        "shot_list: 4-6 scenes separated by | . youtube_tags: 10 comma-separated tags. "
        "instagram_caption: warm, 5-7 hashtags, use 🌙 🤍 🤲 . youtube_title under 60 chars."
    )
    raw = await groq_chat(
        [{"role": "system", "content": CONTENT_SYSTEM}, {"role": "user", "content": user}],
        temperature=0.75, max_tokens=2000)
    p = extract_json(raw)
    return {
        "topic": topic, "video_url": video_url,
        "hook": p.get("hook", ""), "video_concept": p.get("video_concept", ""),
        "shot_list": p.get("shot_list", ""), "script": p.get("script", ""),
        "thumbnail_idea": p.get("thumbnail_idea", ""), "best_time_to_post": p.get("best_time_to_post", ""),
        "youtube_title": p.get("youtube_title", topic), "youtube_description": p.get("youtube_description", ""),
        "youtube_tags": p.get("youtube_tags", ""), "instagram_caption": p.get("instagram_caption", ""),
        "facebook_caption": p.get("facebook_caption", ""), "generated_at": now_iso(),
    }


@api.post("/generate")
async def generate(request: Request):
    body = await request.json()
    topic = (body.get("topic") or "").strip()
    if not topic:
        return JSONResponse({"error": "topic is required"}, status_code=400)
    try:
        return await generate_package(topic, body.get("video_url", ""))
    except Exception as e:
        logger.exception("generate failed")
        return JSONResponse({"error": f"Generation failed: {e}"}, status_code=502)


@api.post("/ingest")
async def ingest(request: Request):
    # MP4 upload path: we accept the multipart form, ignore the binary for now,
    # and generate the package from the topic so the flow still completes.
    form = await request.form()
    topic = (form.get("topic") or "").strip() or "Little Ummah video"
    try:
        data = await generate_package(topic, "")
        data["note"] = "Video received. Captions generated. (Direct upload to platforms needs channel auth.)"
        return data
    except Exception as e:
        return JSONResponse({"error": f"Generation failed: {e}"}, status_code=502)


# ---------- Publish / schedule (records only; social posting needs channel auth) ----------
@api.post("/publish")
async def publish(request: Request):
    body = await request.json()
    doc = {**body, "recorded_at": now_iso()}
    await db.published_items.insert_one(dict(doc))
    return {"status": "recorded", "platform_ids": {},
            "message": "Saved. Auto-posting to platforms will turn on once channel access is granted."}


@api.post("/schedule")
async def schedule(request: Request):
    body = await request.json()
    if not body.get("publish_at"):
        return JSONResponse({"error": "publish_at is required"}, status_code=400)
    doc = {**body, "status": "queued", "queued_at": now_iso()}
    res = await db.scheduled_queue.insert_one(dict(doc))
    return {"scheduled_id": str(res.inserted_id), "status": "queued", "publish_at": body["publish_at"]}


# ---------- Insights ----------
@api.post("/insights/sync")
async def insights_sync():
    items = []
    if YT_API_KEY and YT_CHANNEL_ID:
        try:
            async with httpx.AsyncClient(timeout=40.0) as c:
                vids = await yt_recent_videos(c, 12)
                if vids:
                    ids = ",".join(v["video_id"] for v in vids)
                    stats = await yt_get(c, "videos", {"part": "statistics,snippet", "id": ids})
                    smap = {s["id"]: s for s in stats.get("items", [])}
                    for v in vids:
                        s = smap.get(v["video_id"], {})
                        st = s.get("statistics", {})
                        items.append({
                            "id": v["video_id"], "platform": "yt", "title": v["title"],
                            "views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)),
                            "comments": int(st.get("commentCount", 0)),
                            "published_at": v["published_at"], "thumbnail": v["thumbnail"],
                            "url": f"https://youtu.be/{v['video_id']}", "fetched_at": now_iso(),
                        })
        except Exception as e:
            logger.exception("YT insights sync failed")
            return JSONResponse({"error": f"YouTube error: {e}"}, status_code=502)
    if ig_enabled():
        try:
            async with httpx.AsyncClient(timeout=40.0) as c:
                for m in await ig_media(c, 12):
                    items.append({
                        "id": m["id"], "platform": "ig", "title": (m.get("caption") or "")[:80],
                        "views": 0, "likes": int(m.get("like_count", 0)),
                        "comments": int(m.get("comments_count", 0)),
                        "published_at": m.get("timestamp"), "thumbnail": m.get("thumbnail_url") or m.get("media_url", ""),
                        "url": m.get("permalink", ""), "fetched_at": now_iso(),
                    })
        except Exception:
            logger.exception("IG insights sync failed (non-fatal)")

    await db.insights_cache.delete_many({})
    if items:
        await db.insights_cache.insert_many([dict(i) for i in items])
    return {"synced": len(items), "fetched_at": now_iso()}


@api.get("/insights")
async def insights():
    rows = await db.insights_cache.find({}, {"_id": 0}).to_list(300)
    return {"items": rows}


# ---------- Inbox ----------
CLASSIFY_SYSTEM = (
    "You are the comment moderator and reply writer for Little Ummah, an Islamic kids animation channel. "
    "Audience: Muslim parents with children 2-10. Tone: warm, gentle, never preachy, political or sectarian.\n"
    "Classify each comment into ONE bucket:\n"
    "SAFE = simple positive engagement (praise, emojis, MashaAllah, 'subscribed', 'my kid loves this', short prayers, <=25 words, no questions).\n"
    "REVIEW = questions, religious queries, content requests, feedback, anything theological or >25 words.\n"
    "BLOCK = profanity, hate, spam links, sectarian/political content.\n"
    "For SAFE and REVIEW write a 'suggested_reply': max 2 sentences, warm, address the parent, use at most ONE "
    "Islamic phrase from (Alhamdulillah, MashaAllah, InshaAllah, Allahu Akbar, JazakAllahu khair, Barakallahu feekum), "
    "end with 🤍 or 🌙, never quote Quran/hadith, never make rulings. For BLOCK suggested_reply must be empty.\n"
    'Return ONLY single-line JSON: {"bucket":"SAFE|REVIEW|BLOCK","reason":"short","suggested_reply":"..."}'
)


async def classify_comment(text: str, author: str, post_title: str) -> dict:
    try:
        raw = await groq_chat(
            [{"role": "system", "content": CLASSIFY_SYSTEM},
             {"role": "user", "content": f'Comment by {author} on "{post_title[:80]}":\n{text}'}],
            temperature=0.4, max_tokens=300)
        p = extract_json(raw)
        bucket = p.get("bucket") if p.get("bucket") in ("SAFE", "REVIEW", "BLOCK") else "REVIEW"
        return {"bucket": bucket, "reason": p.get("reason", ""), "suggested_reply": p.get("suggested_reply", "")}
    except Exception:
        return {"bucket": "REVIEW", "reason": "classify_failed", "suggested_reply": ""}


@api.post("/inbox/sync")
async def inbox_sync():
    if not (YT_API_KEY and YT_CHANNEL_ID):
        return JSONResponse({"error": "YouTube not configured"}, status_code=400)

    existing = set()
    async for d in db.inbox_comments.find({}, {"id": 1, "_id": 0}):
        existing.add(d.get("id"))

    new_comments = []
    try:
        async with httpx.AsyncClient(timeout=40.0) as c:
            vids = await yt_recent_videos(c, 10)
            for v in vids:
                if len(new_comments) >= 25:
                    break
                try:
                    data = await yt_get(c, "commentThreads",
                                        {"part": "snippet", "videoId": v["video_id"],
                                         "maxResults": 25, "order": "time", "textFormat": "plainText"})
                except httpx.HTTPStatusError:
                    continue  # comments disabled on this video, etc.
                for t in data.get("items", []):
                    top = t["snippet"]["topLevelComment"]
                    sn = top["snippet"]
                    cid = "yt_" + top["id"]
                    if cid in existing:
                        continue
                    new_comments.append({
                        "id": cid, "platform_comment_id": top["id"], "platform": "yt",
                        "post_id": v["video_id"], "post_title": v["title"],
                        "author_name": sn.get("authorDisplayName", "Anonymous"),
                        "text": sn.get("textOriginal", ""), "created_at": sn.get("publishedAt"),
                    })
                    if len(new_comments) >= 25:
                        break
    except Exception as e:
        logger.exception("inbox sync (YT) failed")
        return JSONResponse({"error": f"YouTube error: {e}"}, status_code=502)

    # Instagram comments (only if configured)
    if ig_enabled():
        try:
            async with httpx.AsyncClient(timeout=40.0) as c:
                for m in await ig_media(c, 8):
                    if len(new_comments) >= 40:
                        break
                    cm = (await c.get(f"{GRAPH_BASE}/{m['id']}/comments",
                                      params={"fields": "id,text,username,timestamp", "limit": 25,
                                              "access_token": FB_PAGE_TOKEN})).json()
                    for cc in cm.get("data", []):
                        cid = "ig_" + cc["id"]
                        if cid in existing:
                            continue
                        new_comments.append({
                            "id": cid, "platform_comment_id": cc["id"], "platform": "ig",
                            "post_id": m["id"], "post_title": (m.get("caption") or "")[:80],
                            "author_name": cc.get("username", "Instagram user"),
                            "text": cc.get("text", ""), "created_at": cc.get("timestamp"),
                        })
        except Exception:
            logger.exception("inbox sync (IG) failed (non-fatal)")

    stored = 0
    for cm in new_comments:
        cls = await classify_comment(cm["text"], cm["author_name"], cm["post_title"])
        doc = {**cm, **cls, "status": "blocked" if cls["bucket"] == "BLOCK" else "pending",
               "classified_at": now_iso()}
        await db.inbox_comments.insert_one(dict(doc))
        stored += 1

    return {"new": stored, "fetched_at": now_iso()}


@api.get("/inbox")
async def inbox():
    rows = await db.inbox_comments.find({}, {"_id": 0}).sort("created_at", -1).to_list(500)
    pending, replied, blocked = [], [], []
    for c in rows:
        st = c.get("status")
        if st in ("auto_replied", "manually_replied"):
            replied.append({**c, "replied_at": c.get("replied_at"), "reply_text": c.get("reply_text", ""),
                            "auto": st == "auto_replied"})
        elif st == "blocked" or c.get("bucket") == "BLOCK":
            blocked.append({**c, "blocked_at": c.get("blocked_at")})
        elif st == "discarded":
            continue
        else:
            pending.append(c)
    return {"pending": pending, "replied": replied, "blocked": blocked, "fetched_at": now_iso()}


@api.post("/inbox/action")
async def inbox_action(request: Request):
    body = await request.json()
    action = body.get("action")
    cid = body.get("id")
    if action not in ("send", "discard", "block", "unblock") or not cid:
        return JSONResponse({"error": "invalid action/id"}, status_code=400)

    if action == "send":
        # Posting to the platform needs channel OAuth; for now we record the reply
        # so the manager can copy/paste it, and mark it as replied.
        await db.inbox_comments.update_one(
            {"id": cid}, {"$set": {"status": "manually_replied", "reply_text": body.get("reply_text", ""),
                                   "replied_at": now_iso(), "auto": False}})
        return {"ok": True, "message": "Reply saved & marked replied (copy it to YouTube for now) 🤍"}
    if action == "discard":
        await db.inbox_comments.update_one({"id": cid}, {"$set": {"status": "discarded"}})
        return {"ok": True, "message": "Comment discarded"}
    if action == "block":
        await db.inbox_comments.update_one({"id": cid}, {"$set": {"status": "blocked", "reason": "manual block",
                                                                  "blocked_at": now_iso()}})
        return {"ok": True, "message": "User blocked"}
    if action == "unblock":
        await db.inbox_comments.update_one({"id": cid}, {"$set": {"status": "pending"}})
        return {"ok": True, "message": "User unblocked"}


@api.get("/inbox/config")
async def get_inbox_config():
    doc = await db.inbox_config.find_one({"_id": "singleton"}, {"_id": 0})
    return doc or {"toggles": {"yt": "review", "ig": "review"},
                   "policy": {"max_age_hours": 48, "daily_cap": 80, "throttle_sec": 45}}


@api.post("/inbox/config")
async def set_inbox_config(request: Request):
    body = await request.json()
    await db.inbox_config.update_one(
        {"_id": "singleton"},
        {"$set": {"toggles": body.get("toggles", {"yt": "review", "ig": "review"}),
                  "policy": body.get("policy", {"max_age_hours": 48, "daily_cap": 80, "throttle_sec": 45}),
                  "updated_at": now_iso()}}, upsert=True)
    return {"ok": True}


app.include_router(api)


@app.on_event("shutdown")
async def shutdown():
    client.close()
