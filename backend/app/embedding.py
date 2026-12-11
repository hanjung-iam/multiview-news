"""bge-m3 向量模型（延遲載入的單例）。

bge-m3 中英文共用同一個向量空間，查詢與文件不需要加前綴。
向量已正規化，餘弦相似度 = 內積。
"""

import asyncio
import logging
import threading

import numpy as np

from app.config import get_settings

log = logging.getLogger(__name__)

MAX_SEQ_LENGTH = 512  # 標題+導言遠低於此長度；限制上限避免異常長文拖慢速度

_model = None
_lock = threading.Lock()


def get_model():
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                from sentence_transformers import SentenceTransformer  # 載入需數秒，延遲到第一次使用

                name = get_settings().embedding_model
                log.info("載入向量模型 %s …", name)
                model = SentenceTransformer(name, device="cpu")
                model.max_seq_length = MAX_SEQ_LENGTH
                _model = model
    return _model


def embed_texts(texts: list[str], batch_size: int = 16) -> np.ndarray:
    return get_model().encode(
        texts, batch_size=batch_size, normalize_embeddings=True, show_progress_bar=False
    )


async def embed_query(text: str) -> np.ndarray:
    """非同步介面：在背景執行緒計算，避免阻塞 FastAPI event loop。"""
    return (await asyncio.to_thread(embed_texts, [text]))[0]


def article_text(title: str, description: str | None, ai_summary: str | None = None) -> str:
    """有 AI 摘要（繁中）時一併納入：英文新聞因此也帶有中文內容，中文查詢較容易找到。"""
    return "\n".join(p for p in (title, description, ai_summary) if p)
