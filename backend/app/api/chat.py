"""AI 新聞助理 API：POST /api/chat，回應為 NDJSON 串流（事件格式見 app/ai/assistant.py）。"""

import json
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from app.ai.assistant import ChatTurn, answer_stream
from app.api.ratelimit import RateLimiter
from app.config import get_settings

router = APIRouter(prefix="/api")

MAX_TURNS = 12            # 只帶最近幾則對話（控制 token 成本）
MAX_QUESTION_CHARS = 1000
# 每個 IP 每分鐘最多 10 個問題（簡易防濫用，見開發筆記 P5）
limiter = RateLimiter(10, message="提問太頻繁，請稍等一分鐘再試")


class ChatRequest(BaseModel):
    messages: Annotated[list[ChatTurn], Field(min_length=1, max_length=40)]

    @field_validator("messages")
    @classmethod
    def _last_is_question(cls, v: list[ChatTurn]) -> list[ChatTurn]:
        if v[-1].role != "user":
            raise ValueError("最後一則訊息必須是使用者的問題")
        if len(v[-1].content) > MAX_QUESTION_CHARS:
            raise ValueError(f"問題請在 {MAX_QUESTION_CHARS} 字以內")
        return v


@router.post("/chat")
async def chat(req: ChatRequest, request: Request):
    if not get_settings().anthropic_api_key:
        raise HTTPException(503, "後端未設定 ANTHROPIC_API_KEY")
    limiter.check(request)

    history = req.messages[-MAX_TURNS:]
    while history and history[0].role != "user":  # API 要求第一則是 user
        history = history[1:]

    async def ndjson():
        async for event in answer_stream(history):
            yield json.dumps(event, ensure_ascii=False) + "\n"

    return StreamingResponse(ndjson(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
