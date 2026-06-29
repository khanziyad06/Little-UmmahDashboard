"""Little Ummah – Content Studio backend (n8n-free, YouTube + Instagram only).
  • Auth          -> single-user JWT login
  • Generation    -> Groq (llama-3.1-8b-instant)
  • Insights      -> YouTube Data API (read key) + Instagram Graph (page token)
  • Inbox         -> comments + auto/AI replies, real posting where possible
"""
import os
import re
import json
import logging
from datetime import datetime, timezone, timedelta
from pathlib import Path

import bcrypt
import jwt
import httpx
from fastapi import FastAPI, APIRouter, Request, Depends, HTTPException
from fastapi.responses import JSONResponse
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv(Path(__file__).parent / ".env")

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger("little-ummah")

MONGO_URL = os.environ["MONGO_URL"]
DB_NAME = os.environ["DB_NAME"]
GROQ_API_KEY = os.environ.get("GROQ_API_KEY", "")
YT_API_KEY = os.environ.get("YT_API_KEY", "")
YT_CHANNEL_ID = os.environ.get("YT_CHANNEL_ID", "")
YT_OAUTH_TOKEN = os.environ.get("YT_OAUTH_TOKEN", "")
FB_PAGE_TOKEN = os.environ.get("FB_PAGE_TOKEN", "")
IG_USER_ID = os.environ.get("IG_USER_ID", "")
JWT_SECRET = os.environ["JWT_SECRET"]
ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "").lower()
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

GROQ_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_MODEL = "llama-3.1-8b-instant"
YT_BASE = "https://www.googleapis.com/youtube/v3"
GRAPH_BASE = "https://graph.facebook.com/v21.0"
AUTO_REPLY = "✨🤍"

client = AsyncIOMotorClient(MONGO_URL)
db = client[DB_NAME]

app = FastAPI(title="Little Ummah Content Studio")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_credentials=True, allow_methods=["*"], allow_headers=["*"],
)

public = APIRouter(prefix="/api")            # no auth
auth_r = APIRouter(prefix="/api/auth")       # no auth (login)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


# ── Auth ───────────────────────────────────────────────────────────
def hash_pw(p: str) -> str:
    return bcrypt.hashpw(p.encode(), bcrypt.gensalt()).decode()


def verify_pw(p: str, h: str) -> bool:
    try:
        return bcrypt.checkpw(p.encode(), h.encode())
    except Exception:
        return False


def make_token(email: str) -> str:
    payload = {"sub": email, "exp": datetime.now(timezone.utc) + timedelta(days=7)}
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


async def require_auth(request: Request) -> dict:
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = jwt.decode(auth[7:], JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status_code=401, detail="Session expired")
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid token")
    user = await db.users.find_one({"email": payload.get("sub")})
    if not user:
        raise HTTPException(status_code=401, detail="User not found")
    return {"email": user["email"]}


api = APIRouter(prefix="/api", dependencies=[Depends(require_auth)])  # protected


@public.get("/")
async def root():
    return {"status": "ok", "service": "little-ummah",
            "youtube": bool(YT_API_KEY and YT_CHANNEL_ID),
            "youtube_can_post": bool(YT_OAUTH_TOKEN),
            "instagram": bool(FB_PAGE_TOKEN and IG_USER_ID), "groq": bool(GROQ_API_KEY)}


@auth_r.post("/login")
async def login(request: Request):
    body = await request.json()
    email = (body.get("email") or "").strip().lower()
    pw = body.get("password") or ""
    user = await db.users.find_one({"email": email})
    if not user or not verify_pw(pw, user["password_hash"]):
        return JSONResponse({"detail": "Invalid email or password"}, status_code=401)
    return {"token": make_token(email), "email": email}


@auth_r.get("/me")
async def me(user: dict = Depends(require_auth)):
    return user


# ── Groq ───────────────────────────────────────────────────────────
async def groq_chat(messages, temperature=0.6, max_tokens=1500) -> str:
    if not GROQ_API_KEY:
        raise RuntimeError("GROQ_API_KEY not set")
    async with httpx.AsyncClient(timeout=60.0) as c:
        r = await c.post(GROQ_URL, headers={"Authorization": f"Bearer {GROQ_API_KEY}"},
                         json={"model": GROQ_MODEL, "messages": messages,
                               "temperature": temperature, "max_tokens": max_tokens})
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]


def extract_json(raw: str) -> dict:
    s, e = raw.find("{"), raw.rfind("}")
    if s == -1 or e == -1:
        return {}
    try:
        return json.loads(raw[s:e + 1].replace("\n", " ").replace("\r", " ").replace("\t", " "))
    except Exception:
        return {}


# ── YouTube / Instagram helpers ────────────────────────────────────
def uploads_playlist(cid: str) -> str:
    return "UU" + cid[2:] if cid.startswith("UC") else cid


async def yt_get(c, path, params):
    r = await c.get(f"{YT_BASE}/{path}", params={**params, "key": YT_API_KEY})
    r.raise_for_status()
    return r.json()


async def yt_recent_videos(c, limit=12):
    data = await yt_get(c, "playlistItems", {"part": "contentDetails,snippet",
                                             "playlistId": uploads_playlist(YT_CHANNEL_ID), "maxResults": limit})
    out = []
    for it in data.get("items", []):
        cd, sn = it.get("contentDetails", {}), it.get("snippet", {})
        if cd.get("videoId"):
            out.append({"video_id": cd["videoId"], "title": sn.get("title", ""),
                        "published_at": cd.get("videoPublishedAt") or sn.get("publishedAt"),
                        "thumbnail": (sn.get("thumbnails", {}).get("medium", {}) or {}).get("url", "")})
    return out


def ig_on() -> bool:
    return bool(FB_PAGE_TOKEN and IG_USER_ID)


async def ig_media(c, limit=12):
    r = await c.get(f"{GRAPH_BASE}/{IG_USER_ID}/media",
                    params={"fields": "id,caption,timestamp,like_count,comments_count,permalink,thumbnail_url,media_url",
                            "limit": limit, "access_token": FB_PAGE_TOKEN})
    return r.json().get("data", [])


async def post_ig_reply(comment_id: str, message: str) -> bool:
    async with httpx.AsyncClient(timeout=30.0) as c:
        r = await c.post(f"{GRAPH_BASE}/{comment_id}/replies",
                         data={"message": message, "access_token": FB_PAGE_TOKEN})
        r.raise_for_status()
        return True


async def post_yt_reply(parent_id: str, message: str) -> bool:
    if not YT_OAUTH_TOKEN:
        return False
    async with httpx.AsyncClient(timeout=30.0) as c:
        r = await c.post(f"{YT_BASE}/comments", params={"part": "snippet"},
                         headers={"Authorization": f"Bearer {YT_OAUTH_TOKEN}"},
                         json={"snippet": {"parentId": parent_id, "textOriginal": message}})
        r.raise_for_status()
        return True


# ── Simple-praise / emoji detection (auto-reply with ✨🤍) ──────────
PRAISE = {"subhanallah", "subhanALLAH", "mashaallah", "mashallah", "alhamdulillah", "alhamdulilah",
          "allahuakbar", "ameen", "amin", "jazakallah", "jazakallahukhair", "barakallah",
          "inshallah", "inshaallah", "subhanallahi", "tabarakallah"}


def is_emoji_only(text: str) -> bool:
    letters = re.sub(r"[^A-Za-z\u0600-\u06FF\u0900-\u097F]", "", text)
    return len(text.strip()) > 0 and len(letters) == 0


def is_simple_praise(text: str) -> bool:
    if not text or not text.strip():
        return False
    if is_emoji_only(text):
        return True
    norm = re.sub(r"[^a-z ]", "", text.lower())
    collapsed = norm.replace(" ", "")
    if not collapsed:
        return True
    if collapsed in PRAISE:
        return True
    if len(norm.split()) <= 3:
        for p in PRAISE:
            if p in collapsed:
                return True
    return False


# ── Content generation ─────────────────────────────────────────────
CONTENT_SYSTEM = (
    "You are the content strategist for Little Ummah, an Islamic kids animation channel on YouTube and "
    "Instagram. Audience: Muslim parents with children 2-10. Tone: warm, loving, joyful, never preachy. "
    "Use light Islamic phrases naturally. Signature emojis: 🌙 🤍 🌸 🤲 ✨."
)


async def generate_package(topic, video_url=""):
    user = (f"Create a COMPLETE content package for: {topic}\n"
            "Return ONLY single-line JSON, no markdown, every string one line, keys exactly: "
            '{"hook":"","video_concept":"","shot_list":"","script":"","thumbnail_idea":"",'
            '"best_time_to_post":"","youtube_title":"","youtube_description":"","youtube_tags":"",'
            '"instagram_caption":"","facebook_caption":""}\n'
            "shot_list: 4-6 scenes separated by | . youtube_tags: 10 comma-separated. "
            "instagram_caption warm with 5-7 hashtags and 🌙🤍🤲 . (facebook_caption may stay empty.)")
    raw = await groq_chat([{"role": "system", "content": CONTENT_SYSTEM},
                           {"role": "user", "content": user}], 0.75, 2000)
    p = extract_json(raw)
    return {"topic": topic, "video_url": video_url, "hook": p.get("hook", ""),
            "video_concept": p.get("video_concept", ""), "shot_list": p.get("shot_list", ""),
            "script": p.get("script", ""), "thumbnail_idea": p.get("thumbnail_idea", ""),
            "best_time_to_post": p.get("best_time_to_post", ""), "youtube_title": p.get("youtube_title", topic),
            "youtube_description": p.get("youtube_description", ""), "youtube_tags": p.get("youtube_tags", ""),
            "instagram_caption": p.get("instagram_caption", ""), "facebook_caption": p.get("facebook_caption", ""),
            "generated_at": now_iso()}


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
    form = await request.form()
    topic = (form.get("topic") or "").strip() or "Little Ummah video"
    try:
        data = await generate_package(topic, "")
        data["note"] = "Video received. Captions generated."
        return data
    except Exception as e:
        return JSONResponse({"error": f"Generation failed: {e}"}, status_code=502)


@api.post("/publish")
async def publish(request: Request):
    body = await request.json()
    await db.published_items.insert_one({**body, "recorded_at": now_iso()})
    return {"status": "recorded", "platform_ids": {}, "message": "Saved."}


@api.post("/schedule")
async def schedule(request: Request):
    body = await request.json()
    if not body.get("publish_at"):
        return JSONResponse({"error": "publish_at is required"}, status_code=400)
    res = await db.scheduled_queue.insert_one({**body, "status": "queued", "queued_at": now_iso()})
    return {"scheduled_id": str(res.inserted_id), "status": "queued", "publish_at": body["publish_at"]}


# ── Insights ───────────────────────────────────────────────────────
@api.post("/insights/sync")
async def insights_sync():
    items = []
    if YT_API_KEY and YT_CHANNEL_ID:
        try:
            async with httpx.AsyncClient(timeout=40.0) as c:
                vids = await yt_recent_videos(c, 12)
                if vids:
                    stats = await yt_get(c, "videos", {"part": "statistics,snippet",
                                                       "id": ",".join(v["video_id"] for v in vids)})
                    smap = {s["id"]: s for s in stats.get("items", [])}
                    for v in vids:
                        st = smap.get(v["video_id"], {}).get("statistics", {})
                        items.append({"id": v["video_id"], "platform": "yt", "title": v["title"],
                                      "views": int(st.get("viewCount", 0)), "likes": int(st.get("likeCount", 0)),
                                      "comments": int(st.get("commentCount", 0)), "published_at": v["published_at"],
                                      "thumbnail": v["thumbnail"], "url": f"https://youtu.be/{v['video_id']}",
                                      "fetched_at": now_iso()})
        except Exception as e:
            logger.exception("YT insights")
            return JSONResponse({"error": f"YouTube error: {e}"}, status_code=502)
    if ig_on():
        try:
            async with httpx.AsyncClient(timeout=40.0) as c:
                for m in await ig_media(c, 12):
                    items.append({"id": m["id"], "platform": "ig", "title": (m.get("caption") or "")[:80],
                                  "views": 0, "likes": int(m.get("like_count", 0)),
                                  "comments": int(m.get("comments_count", 0)), "published_at": m.get("timestamp"),
                                  "thumbnail": m.get("thumbnail_url") or m.get("media_url", ""),
                                  "url": m.get("permalink", ""), "fetched_at": now_iso()})
        except Exception:
            logger.exception("IG insights (non-fatal)")
    await db.insights_cache.delete_many({})
    if items:
        await db.insights_cache.insert_many([dict(i) for i in items])
    return {"synced": len(items), "fetched_at": now_iso()}


@api.get("/insights")
async def insights():
    return {"items": await db.insights_cache.find({}, {"_id": 0}).to_list(300)}


# ── Inbox ──────────────────────────────────────────────────────────
CLASSIFY_SYSTEM = (
    "You are the comment reply writer for Little Ummah, an Islamic kids animation channel. "
    "Audience: Muslim parents. Tone: warm, gentle, never preachy/political/sectarian.\n"
    "Classify into ONE bucket: SAFE (positive engagement), REVIEW (questions/feedback/theological/>25 words), "
    "BLOCK (profanity/hate/spam/sectarian/political).\n"
    "For SAFE/REVIEW write suggested_reply: max 2 sentences, warm, at most ONE phrase from "
    "(Alhamdulillah, MashaAllah, InshaAllah, Allahu Akbar, JazakAllahu khair), end with 🤍 or 🌙, "
    "never quote Quran/hadith, never make rulings. BLOCK suggested_reply empty.\n"
    'Return ONLY single-line JSON: {"bucket":"SAFE|REVIEW|BLOCK","reason":"short","suggested_reply":"..."}'
)


async def classify_comment(text, author, post_title):
    try:
        raw = await groq_chat([{"role": "system", "content": CLASSIFY_SYSTEM},
                               {"role": "user", "content": f'Comment by {author} on "{post_title[:80]}":\n{text}'}],
                              0.4, 300)
        p = extract_json(raw)
        bucket = p.get("bucket") if p.get("bucket") in ("SAFE", "REVIEW", "BLOCK") else "REVIEW"
        return {"bucket": bucket, "reason": p.get("reason", ""), "suggested_reply": p.get("suggested_reply", "")}
    except Exception:
        return {"bucket": "REVIEW", "reason": "classify_failed", "suggested_reply": ""}


@api.post("/inbox/sync")
async def inbox_sync():
    if not (YT_API_KEY and YT_CHANNEL_ID):
        return JSONResponse({"error": "YouTube not configured"}, status_code=400)
    seen = {d.get("id") async for d in db.inbox_comments.find({}, {"id": 1, "_id": 0})}
    fresh = []
    try:
        async with httpx.AsyncClient(timeout=40.0) as c:
            for v in await yt_recent_videos(c, 10):
                if len(fresh) >= 25:
                    break
                try:
                    data = await yt_get(c, "commentThreads", {"part": "snippet", "videoId": v["video_id"],
                                                              "maxResults": 25, "order": "time", "textFormat": "plainText"})
                except httpx.HTTPStatusError:
                    continue
                for t in data.get("items", []):
                    top = t["snippet"]["topLevelComment"]
                    sn = top["snippet"]
                    cid = "yt_" + top["id"]
                    if cid in seen:
                        continue
                    fresh.append({"id": cid, "platform_comment_id": top["id"], "platform": "yt",
                                  "post_id": v["video_id"], "post_title": v["title"],
                                  "author_name": sn.get("authorDisplayName", "Anonymous"),
                                  "text": sn.get("textOriginal", ""), "created_at": sn.get("publishedAt")})
                    if len(fresh) >= 25:
                        break
    except Exception as e:
        logger.exception("inbox YT")
        return JSONResponse({"error": f"YouTube error: {e}"}, status_code=502)

    if ig_on():
        try:
            async with httpx.AsyncClient(timeout=40.0) as c:
                for m in await ig_media(c, 8):
                    if len(fresh) >= 40:
                        break
                    cm = (await c.get(f"{GRAPH_BASE}/{m['id']}/comments",
                                      params={"fields": "id,text,username,timestamp", "limit": 25,
                                              "access_token": FB_PAGE_TOKEN})).json()
                    for cc in cm.get("data", []):
                        cid = "ig_" + cc["id"]
                        if cid in seen:
                            continue
                        fresh.append({"id": cid, "platform_comment_id": cc["id"], "platform": "ig",
                                      "post_id": m["id"], "post_title": (m.get("caption") or "")[:80],
                                      "author_name": cc.get("username", "Instagram user"),
                                      "text": cc.get("text", ""), "created_at": cc.get("timestamp")})
        except Exception:
            logger.exception("inbox IG (non-fatal)")

    stored = 0
    for cm in fresh:
        if is_simple_praise(cm["text"]):
            # Praise / emoji-only → auto reply with ✨🤍, and post it where we can.
            posted = False
            try:
                if cm["platform"] == "ig":
                    posted = await post_ig_reply(cm["platform_comment_id"], AUTO_REPLY)
                elif cm["platform"] == "yt":
                    posted = await post_yt_reply(cm["platform_comment_id"], AUTO_REPLY)
            except Exception:
                posted = False
            doc = {**cm, "bucket": "SAFE", "reason": "praise/emoji", "suggested_reply": AUTO_REPLY,
                   "status": "auto_replied" if posted else "pending",
                   "reply_text": AUTO_REPLY if posted else "", "auto": posted,
                   "replied_at": now_iso() if posted else None, "classified_at": now_iso()}
        else:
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
    for cm in rows:
        st = cm.get("status")
        if st in ("auto_replied", "manually_replied"):
            replied.append({**cm, "reply_text": cm.get("reply_text", ""), "auto": st == "auto_replied"})
        elif st == "blocked" or cm.get("bucket") == "BLOCK":
            blocked.append(cm)
        elif st == "discarded":
            continue
        else:
            pending.append(cm)
    return {"pending": pending, "replied": replied, "blocked": blocked, "fetched_at": now_iso()}


@api.post("/inbox/action")
async def inbox_action(request: Request):
    body = await request.json()
    action, cid = body.get("action"), body.get("id")
    if action not in ("send", "discard", "block", "unblock") or not cid:
        return JSONResponse({"error": "invalid action/id"}, status_code=400)

    if action == "send":
        doc = await db.inbox_comments.find_one({"id": cid})
        if not doc:
            return JSONResponse({"error": "comment not found"}, status_code=404)
        text = (body.get("reply_text") or doc.get("suggested_reply") or "").strip()
        if not text:
            return JSONResponse({"error": "reply is empty"}, status_code=400)
        platform, pcid = doc.get("platform"), doc.get("platform_comment_id")
        try:
            if platform == "ig":
                await post_ig_reply(pcid, text)
                msg = "Reply posted to Instagram 🤍"
            elif platform == "yt":
                if YT_OAUTH_TOKEN:
                    await post_yt_reply(pcid, text)
                    msg = "Reply posted to YouTube 🤍"
                else:
                    await db.inbox_comments.update_one({"id": cid}, {"$set": {
                        "status": "manually_replied", "reply_text": text, "replied_at": now_iso(), "auto": False}})
                    return {"ok": True, "posted": False,
                            "message": "Reply saved. Connect YouTube channel (OAuth) to post automatically."}
            else:
                msg = "Reply recorded"
        except Exception as e:
            logger.exception("post reply failed")
            return JSONResponse({"error": f"Could not post reply: {e}"}, status_code=502)
        await db.inbox_comments.update_one({"id": cid}, {"$set": {
            "status": "manually_replied", "reply_text": text, "replied_at": now_iso(), "auto": False}})
        return {"ok": True, "posted": True, "message": msg}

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
async def get_cfg():
    doc = await db.inbox_config.find_one({"_id": "singleton"}, {"_id": 0})
    return doc or {"toggles": {"yt": "review", "ig": "review"},
                   "policy": {"max_age_hours": 48, "daily_cap": 80, "throttle_sec": 45}}


@api.post("/inbox/config")
async def set_cfg(request: Request):
    body = await request.json()
    await db.inbox_config.update_one({"_id": "singleton"}, {"$set": {
        "toggles": body.get("toggles", {"yt": "review", "ig": "review"}),
        "policy": body.get("policy", {"max_age_hours": 48, "daily_cap": 80, "throttle_sec": 45}),
        "updated_at": now_iso()}}, upsert=True)
    return {"ok": True}


app.include_router(public)
app.include_router(auth_r)
app.include_router(api)


@app.on_event("startup")
async def seed_user():
    await db.users.create_index("email", unique=True)
    if not ADMIN_EMAIL:
        return
    existing = await db.users.find_one({"email": ADMIN_EMAIL})
    if not existing:
        await db.users.insert_one({"email": ADMIN_EMAIL, "password_hash": hash_pw(ADMIN_PASSWORD),
                                   "created_at": now_iso()})
        logger.info("Seeded user %s", ADMIN_EMAIL)
    elif not verify_pw(ADMIN_PASSWORD, existing["password_hash"]):
        await db.users.update_one({"email": ADMIN_EMAIL}, {"$set": {"password_hash": hash_pw(ADMIN_PASSWORD)}})
        logger.info("Updated password for %s", ADMIN_EMAIL)


@app.on_event("shutdown")
async def shutdown():
    client.close()
