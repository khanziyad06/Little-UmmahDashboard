from fastapi import FastAPI, APIRouter, Request
from fastapi.responses import Response
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import httpx
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field, ConfigDict
from typing import List
import uuid
from datetime import datetime, timezone


ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# Create the main app without a prefix
app = FastAPI()

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")


# Define Models
class StatusCheck(BaseModel):
    model_config = ConfigDict(extra="ignore")  # Ignore MongoDB's _id field
    
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    client_name: str
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class StatusCheckCreate(BaseModel):
    client_name: str

# Add your routes to the router instead of directly to app
@api_router.get("/")
async def root():
    return {"message": "Hello World"}

@api_router.post("/status", response_model=StatusCheck)
async def create_status_check(input: StatusCheckCreate):
    status_dict = input.model_dump()
    status_obj = StatusCheck(**status_dict)
    
    # Convert to dict and serialize datetime to ISO string for MongoDB
    doc = status_obj.model_dump()
    doc['timestamp'] = doc['timestamp'].isoformat()
    
    _ = await db.status_checks.insert_one(doc)
    return status_obj

@api_router.get("/status", response_model=List[StatusCheck])
async def get_status_checks():
    # Exclude MongoDB's _id field from the query results
    status_checks = await db.status_checks.find({}, {"_id": 0}).to_list(1000)
    
    # Convert ISO string timestamps back to datetime objects
    for check in status_checks:
        if isinstance(check['timestamp'], str):
            check['timestamp'] = datetime.fromisoformat(check['timestamp'])
    
    return status_checks

# ── n8n Webhook Proxy ──────────────────────────────────────────────
# Forwards dashboard requests to the user's n8n instance server-side so
# the browser never hits CORS. The dashboard sends the n8n base URL in
# the x-n8n-url header. Path maps to {base}/webhook/{path}.
# ───────────────────────────────────────────────────────────────────
@app.api_route("/api/n8n/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
async def n8n_proxy(path: str, request: Request):
    n8n_base = request.headers.get("x-n8n-url", "").rstrip("/")
    if not n8n_base:
        return Response(
            content='{"error":"x-n8n-url header is missing"}',
            status_code=400,
            media_type="application/json",
        )

    target_url = f"{n8n_base}/webhook/{path}"

    fwd_headers = {"ngrok-skip-browser-warning": "true"}
    if request.headers.get("x-ziyma-key"):
        fwd_headers["x-ziyma-key"] = request.headers["x-ziyma-key"]
    content_type = request.headers.get("content-type", "")
    if content_type:
        fwd_headers["content-type"] = content_type

    body = await request.body()
    query = str(request.query_params) if request.query_params else ""
    full_url = f"{target_url}?{query}" if query else target_url

    req_kwargs = {"method": request.method, "url": full_url, "headers": fwd_headers}
    if request.method in ("POST", "PUT", "PATCH") or body:
        req_kwargs["content"] = body

    async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as http_client:
        try:
            resp = await http_client.request(**req_kwargs)
            logger.info("PROXY %s %s -> %s", request.method, full_url, resp.status_code)
        except httpx.ConnectError:
            return Response(
                content='{"error":"Cannot reach n8n. Is it running and is the URL correct?"}',
                status_code=502, media_type="application/json",
            )
        except httpx.TimeoutException:
            return Response(
                content='{"error":"n8n request timed out"}',
                status_code=504, media_type="application/json",
            )

    return Response(
        content=resp.content,
        status_code=resp.status_code,
        media_type=resp.headers.get("content-type", "application/json"),
    )


# Include the router in the main app
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()