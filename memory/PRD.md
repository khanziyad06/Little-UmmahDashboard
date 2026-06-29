# Little Ummah — Content Studio (n8n-free, YouTube + Instagram)

## Overview
Self-contained content dashboard for the Little Ummah Islamic kids channel. n8n fully removed.
Single-user login. Static HTML/JS frontend (/app/frontend/public, port 3000) + FastAPI backend
(/api, port 8001) + MongoDB.

## Auth (single user)
- Login: email khantahseen025@ymail.com / password Littleummah12345 (seeded from backend/.env).
- JWT Bearer token stored in localStorage 'lu_token'. All /api/* protected except /api/ and /api/auth/login.

## Features (verified by testing agent iteration_1, 7/8 + logout fix)
- AI content generation — Groq (llama-3.1-8b-instant). ✅
- Insights — real YouTube channel video stats (views/likes/comments). ✅
- Inbox — real YouTube comments classified: simple praise/emoji (subhanallah, mashaallah, alhamdulillah,
  emoji-only) get auto-reply "✨🤍"; others get an AI-suggested reply. ✅
- Send reply — Instagram posts via Graph API; YouTube saves with posted:false (needs OAuth). ✅
- Settings — only Channel + Instagram + policy + data (NO n8n, NO Facebook). ✅
- Logout button in sidebar. ✅
- Facebook removed everywhere per user request.

## Integrations (backend/.env)
- GROQ_API_KEY ✅ | YT_API_KEY + YT_CHANNEL_ID ✅ (read-only)
- YT_OAUTH_TOKEN (empty) — needed to POST replies to YouTube.
- FB_PAGE_TOKEN + IG_USER_ID — token currently manages NO FB Page (me/accounts empty) so IG read/post
  fails until a proper Instagram-Business-linked Page token is supplied.

## Known limitations / backlog
- YouTube reply POSTING needs OAuth as the channel (API key is read-only).
- Instagram needs a Page access token whose Page is linked to the IG Business account.
- History/dashboard stats still in browser localStorage.
- app.js has dead n8n/Facebook code branches (not exposed in UI) — could be cleaned later.
- Static site served via react-scripts dev server (bundle is no-op); editing index.html needs a
  frontend restart to recompile the HTML template.

## Security
- GROQ_API_KEY and FB_PAGE_TOKEN were shared in plaintext — recommend rotating.
