import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.chat import router as chat_router
from app.api.routes import router
from app.config import get_settings
from app.db import close_pool, get_pool, init_pool
from app.embedding import get_model

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_pool()
    # 在背景預先載入向量模型（約 10–30 秒），伺服器不必等它就能開始服務
    warmup = asyncio.create_task(asyncio.to_thread(get_model))
    yield
    warmup.cancel()
    await close_pool()


app = FastAPI(title="AI 新聞整合平台 API", version="0.3.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().frontend_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(chat_router)


@app.get("/health")
async def health() -> dict:
    async with get_pool().acquire() as conn:
        article_count = await conn.fetchval("select count(*) from public.articles")
    return {"status": "ok", "articles": article_count}
