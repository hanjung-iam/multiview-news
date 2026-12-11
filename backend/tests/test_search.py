from uuid import uuid4

from app.search import escape_like, rrf_merge


def test_rrf_rewards_items_in_both_lists():
    a, b, c = uuid4(), uuid4(), uuid4()
    scores = rrf_merge([a, b], [b, c])
    assert max(scores, key=scores.get) == b  # 兩邊都有出現的排第一
    assert scores[a] > scores[c]             # 同樣只出現一次，名次較前者分數較高


def test_escape_like():
    assert escape_like("100%_a\\b") == "100\\%\\_a\\\\b"
