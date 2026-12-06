from datetime import date, timedelta

from memory_hub.review_cards import ReviewCardStore
from memory_hub.store import MemoryStore


def test_fixed_intervals_again_and_due_queue(tmp_path):
    database = tmp_path / "memory.db"
    notes = MemoryStore(database)
    note = notes.add("记忆内容", title="测试记忆")
    cards = ReviewCardStore(database)
    first_day = date(2026, 12, 1)

    card = cards.create(note["id"], "记忆内容", "问题？", "答案。", today=first_day)
    assert card["due_on"] == first_day.isoformat()
    assert cards.count_due(today=first_day) == 1
    assert cards.next_due_on(today=first_day) is None

    expected_intervals = (1, 3, 7, 14, 30, 30)
    current_day = first_day
    for review_count, interval in enumerate(expected_intervals, start=1):
        card = cards.answer(card["id"], remembered=True, today=current_day)
        assert card["interval_days"] == interval
        assert card["due_on"] == (current_day + timedelta(days=interval)).isoformat()
        assert card["review_count"] == review_count
        current_day = date.fromisoformat(card["due_on"])

    card = cards.answer(card["id"], remembered=False, today=current_day)
    assert card["interval_days"] == 1
    assert card["review_count"] == 0
    assert card["due_on"] == (current_day + timedelta(days=1)).isoformat()
    assert cards.next_due_on(today=current_day) == card["due_on"]
    assert cards.due(today=current_day + timedelta(days=1))[0]["title"] == "测试记忆"
