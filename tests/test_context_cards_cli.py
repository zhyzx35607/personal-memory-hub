from pathlib import Path

from memory_hub import cli
from memory_hub.store import MemoryStore


class FakeStdin:
    def __init__(self, interactive: bool) -> None:
        self.interactive = interactive

    def isatty(self) -> bool:
        return self.interactive


def add_memory(database: Path) -> int:
    store = MemoryStore(database)
    try:
        return int(store.add("Selected context-card body", title="Selected memory")["id"])
    finally:
        store.close()


def test_context_card_cancel_leaves_no_file_after_preview_confirmation(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    database = tmp_path / "memory.sqlite3"
    memory_id = add_memory(database)
    output = tmp_path / "not-created" / "context-card.md"
    monkeypatch.setattr(cli.sys, "stdin", FakeStdin(interactive=True))
    preview: list[str] = []

    def decline(prompt: str) -> str:
        assert "确认导出" in prompt
        preview.append(capsys.readouterr().out)
        assert not output.parent.exists()
        return "n"

    monkeypatch.setattr("builtins.input", decline)

    result = cli.main([
        "--db", str(database), "context-card", "--id", str(memory_id),
        "--out", str(output),
    ])

    assert result == 0
    assert not output.parent.exists()
    assert "将导出的完整上下文卡片预览" in preview[0]
    assert "Selected context-card body" in preview[0]
    assert "已取消导出" in capsys.readouterr().out


def test_context_card_yes_exports_in_noninteractive_mode_without_prompt(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    database = tmp_path / "memory.sqlite3"
    memory_id = add_memory(database)
    output = tmp_path / "nested" / "context-card.md"
    monkeypatch.setattr(cli.sys, "stdin", FakeStdin(interactive=False))

    def unexpected_prompt(prompt: str) -> str:
        raise AssertionError(f"unexpected confirmation prompt: {prompt}")

    monkeypatch.setattr("builtins.input", unexpected_prompt)

    result = cli.main([
        "--db", str(database), "context-card", "--id", str(memory_id),
        "--out", str(output), "--yes",
    ])

    assert result == 0
    assert output.read_text(encoding="utf-8").find("Selected context-card body") >= 0
    assert "已导出上下文卡片" in capsys.readouterr().out
