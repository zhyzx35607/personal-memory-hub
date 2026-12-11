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


def test_cards_can_be_filtered_by_review_status(tmp_path):
    day = date(2026, 12, 1)
    notes = MemoryStore(tmp_path / "memory.db")
    note = notes.add("原始内容", title="来源记忆")
    cards = ReviewCardStore(memory_store=notes)

    due = cards.create(note["id"], "原始内容", "到期问题", "答案", today=day)
    scheduled = cards.create(note["id"], "原始内容", "已记住的问题", "答案", today=day)
    scheduled = cards.answer(scheduled["id"], remembered=True, today=day)
    paused = cards.create(note["id"], "原始内容", "暂停的问题", "答案", today=day)
    cards.set_paused(paused["id"], True)

    assert [card["id"] for card in cards.list("due", today=day)] == [due["id"]]
    assert cards.list("due", today=day)[0]["status"] == "due"
    assert [card["id"] for card in cards.list("scheduled", today=day)] == [scheduled["id"]]
    assert cards.list("scheduled", today=day)[0]["status"] == "scheduled"
    assert [card["id"] for card in cards.for_note(note["id"], "paused", day)] == [paused["id"]]
    assert cards.get(paused["id"], today=day)["status"] == "paused"
    assert {card["id"] for card in cards.list(today=day)} == {
        due["id"], scheduled["id"], paused["id"]
    }

    try:
        cards.list("unknown", today=day)
    except ValueError as error:
        assert "all, due, scheduled, paused" in str(error)
    else:
        raise AssertionError("unknown status should be rejected")


def test_cards_inherit_and_filter_source_memory_tags(tmp_path):
    notes = MemoryStore(tmp_path / "memory.db")
    tagged = notes.add("一条学习记忆", tags=["学习", "计划"], title="学习计划")
    other = notes.add("另一条记忆", tags=["工作"], title="工作记录")
    cards = ReviewCardStore(memory_store=notes)

    learning_card = cards.create(tagged["id"], "学习记忆", "今天学了什么？", "SQLite")
    cards.create(other["id"], "另一条记忆", "工作是什么？", "工作记录")

    assert learning_card["tags"] == ["学习", "计划"]
    assert set(cards.tags()) == {"学习", "计划", "工作"}
    assert [card["id"] for card in cards.list(tag="学习")] == [learning_card["id"]]
    assert cards.list(tag="不存在") == []
