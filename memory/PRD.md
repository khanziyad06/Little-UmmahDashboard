# Little Ummah — Content Studio (n8n-free)

## What this is
A self-contained content dashboard for the Little Ummah Islamic kids' animation channel.
Originally orchestrated by n8n; **n8n has been fully removed**. All logic now runs in the
FastAPI backend with MongoDB.

## Architecture
- **Frontend**: static dashboard served on port 3000 (`/app/frontend/public/` — index.html, app.js, style.css). Calls the backend at `/api/*` (same origin).
- **Backend**: `/app/backend/server.py` (FastAPI). Endpoints:
  - `POST /api/generate` — Groq (llama-3.1-8b-instant) content package
  - `POST /api/ingest` — MP4 form upload → generates package from topic
  - `POST /api/publish`, `POST /api/schedule` — record decisions / queue (social posting deferred)
  - `POST /api/insights/sync` + `GET /api/insights` — YouTube channel video stats (+ IG when configured)
  - `POST /api/inbox/sync` + `GET /api/inbox` — fetch YouTube/IG comments, Groq classify (SAFE/REVIEW/BLOCK) + on-brand reply, group
  - `POST /api/inbox/action` — send(record)/discard/block/unblock
  - `GET|POST /api/inbox/config` — toggles + policy
- **Storage**: MongoDB collections `insights_cache`, `inbox_comments`, `inbox_config`, `scheduled_queue`, `published_items`.

## Integrations (keys in backend/.env)
- **Groq** (`GROQ_API_KEY`) — content generation + comment classification. ✅ working.
- **YouTube Data API v3** (`YT_API_KEY`, `YT_CHANNEL_ID`) — read-only, no OAuth. ✅ working (12 videos, real stats; 14+ comments classified).
- **Instagram Graph** (`FB_PAGE_TOKEN`, `IG_USER_ID`) — connected; insights/comments light up if token has `instagram_basic` + `instagram_manage_comments` + `pages_read_engagement` scopes.

## Verified (Jun 2026)
- Public URL `/api/insights` → 12 YT videos with live views/likes/comments.
- Public URL `/api/inbox` → 39 pending comments, each with AI reply using Islamic phrases (MashaAllah, Alhamdulillah, InshaAllah, Allahu Akbar…).
- Content generation produces full package (hook, script, captions, hashtags).

## Known limitations / backlog
- **Auto-POSTING replies to YouTube** requires OAuth as the channel (owner-level). Currently the dashboard generates + records the reply (copy/paste); posting flips on when channel OAuth is added. (Agreed with user.)
- Direct publishing to YT/IG/FB also needs channel auth + Meta app review.
- History/dashboard stats still in browser localStorage (could move to Mongo for multi-device).
- **Security**: GROQ_API_KEY and FB_PAGE_TOKEN were shared in plaintext earlier — recommend rotating them.

## Screenshot note
The screenshot tool reloads this static SPA on capture, so in-page nav (Insights/Inbox tabs) can't be screenshotted; functionality verified via API calls on the public URL.
