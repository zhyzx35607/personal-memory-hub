"""Functional checks for contact-linked memory context."""

from pathlib import Path

from memory_hub.people import PeopleStore
from memory_hub.store import MemoryStore


def test_contact_memories_and_topics_stay_separate_after_reopen(tmp_path: Path) -> None:
    database = tmp_path / "contacts.sqlite3"
    memories = MemoryStore(database)
    early = memories.add(
        "林岚提到正在准备第一次公开演讲。",
        title="演讲准备",
        created_at="2026-10-02T09:00:00+00:00",
    )
    later = memories.add(
        "林岚决定先向三位同事试讲，再调整开场。",
        title="试讲计划",
        created_at="2026-11-16T11:00:00+00:00",
    )
    other = memories.add("周远正在比较两种自行车通勤路线。", title="通勤路线")
    memories.close()

    contacts = PeopleStore(database)
    lan = contacts.add("林岚", aliases=["小岚"], remarks="认识于读书会。")
    zhou = contacts.add("周远", aliases=["阿远"])
    contacts.update(lan["id"], aliases=["小岚", "岚姐"], remarks="认识于读书会，喜欢演讲。")
    contacts.link_memory(lan["id"], early["id"])
    contacts.link_memory(lan["id"], later["id"])
    contacts.link_memory(zhou["id"], other["id"])
    lan_topic = contacts.add_topic(lan["id"], "想听听她试讲后的感受。")
    zhou_topic = contacts.add_topic(zhou["id"], "问问他最后选择了哪条路线。")
    contacts.edit_topic(zhou["id"], zhou_topic["id"], "问问他最后选了哪条通勤路线。")
    contacts.complete_topic(lan["id"], lan_topic["id"])
    contacts.close()

    # Reopening the same database models a fresh application process.
    reopened = PeopleStore(database)
    lan_page = reopened.show("岚姐")
    zhou_page = reopened.show("阿远")
    assert lan_page is not None and zhou_page is not None
    assert set(lan_page["aliases"]) == {"岚姐", "小岚"}
    assert lan_page["remarks"] == "认识于读书会，喜欢演讲。"
    assert [item["id"] for item in lan_page["linked_memories"]] == [early["id"], later["id"]]
    assert [item["title"] for item in lan_page["linked_memories"]] == ["演讲准备", "试讲计划"]
    assert [item["source_ref"]["href"] for item in lan_page["linked_memories"]] == [
        f"/records/{early['id']}", f"/records/{later['id']}"
    ]
    assert [item["id"] for item in zhou_page["linked_memories"]] == [other["id"]]
    assert all("自行车" not in item["content"] for item in lan_page["linked_memories"])
    assert all("演讲" not in item["content"] for item in zhou_page["linked_memories"])
    assert lan_page["topics"][0]["id"] == lan_topic["id"]
    assert lan_page["topics"][0]["completed_at"] is not None
    assert zhou_page["topics"][0]["id"] == zhou_topic["id"]
    assert zhou_page["topics"][0]["content"] == "问问他最后选了哪条通勤路线。"
    assert zhou_page["topics"][0]["completed_at"] is None
    assert "演讲准备" in lan_page["review_sheet"]
    assert f"/records/{early['id']}" in lan_page["review_sheet"]
    assert "试讲后的感受" not in lan_page["review_sheet"]
    assert "通勤路线" not in lan_page["review_sheet"]
    assert "问问他最后选了哪条通勤路线。" in zhou_page["review_sheet"]
    assert "试讲后的感受" not in zhou_page["review_sheet"]
    reopened.close()


def test_editing_contact_note_preserves_original_memory_link(tmp_path: Path) -> None:
    database = tmp_path / "contact-note.sqlite3"
    memories = MemoryStore(database)
    original = memories.add("双方讨论了新的入职培训安排。", title="培训安排")
    memories.close()

    contacts = PeopleStore(database)
    person = contacts.add("许青")
    saved = contacts.note(
        person["id"], "下次再聊培训安排。", memory_ids=[original["id"]]
    )["note"]
    updated = contacts.edit_note(saved["id"], content="下次确认培训开始日期。")

    assert updated is not None
    assert updated["content"] == "下次确认培训开始日期。"
    assert updated["memories"][0]["id"] == original["id"]
    assert updated["memories"][0]["source_ref"]["href"] == f"/records/{original['id']}"
    assert contacts.memories.get(original["id"])["content"] == "双方讨论了新的入职培训安排。"
    contacts.close()
