"""簡易頻率限制（存在記憶體，重啟歸零）。部署上線前應改為依登入使用者計次（見開發筆記 P1、P5）。"""

import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request


class RateLimiter:
    def __init__(self, limit: int, per_seconds: int = 60, message: str = "請求太頻繁，請稍後再試"):
        self.limit, self.per, self.message = limit, per_seconds, message
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def check(self, request: Request) -> None:
        key = request.client.host if request.client else "unknown"
        now = time.monotonic()
        q = self._hits[key]
        while q and now - q[0] > self.per:
            q.popleft()
        if len(q) >= self.limit:
            raise HTTPException(429, self.message)
        q.append(now)
