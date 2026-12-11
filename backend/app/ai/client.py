"""Anthropic 非同步 client（單例）。"""

from functools import lru_cache

import anthropic

from app.config import get_settings

# 安全分類器拒絕回應時，由 API 自動改用備援模型重新執行
FALLBACK_BETA = "server-side-fallback-2026-07-01"


@lru_cache
def get_client() -> anthropic.AsyncAnthropic:
    key = get_settings().anthropic_api_key
    if not key:
        raise RuntimeError("未設定 ANTHROPIC_API_KEY")
    return anthropic.AsyncAnthropic(api_key=key, max_retries=3)
