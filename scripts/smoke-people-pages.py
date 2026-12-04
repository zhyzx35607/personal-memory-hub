"""Exercise the installed CLI, HTTP people pages, and real MCP transport."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from memory_hub.people import PeopleStore
from memory_hub.store import MemoryStore
from memory_hub.web import create_handler

ROOT = Path(__file__).resolve().parents[1]
_sibling_cli = Path(sys.executable).with_name("memory-hub")
CLI = _sibling_cli if _sibling_cli.is_file() else Path(shutil.which("memory-hub") or _sibling_cli)


def run_cli(database: Path, *arguments: str) -> str:
    result = subprocess.run(
        [str(CLI), "--db", str(database), *arguments],
        cwd=ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise RuntimeError(f"memory-hub {' '.join(arguments)} failed: {result.stderr}")
    return result.stdout


def json_cli(database: Path, *arguments: str) -> object:
    return json.loads(run_cli(database, *arguments, "--json"))


def json_request(url: str, method: str = "GET", body: dict[str, object] | None = None) -> object:
    payload = json.dumps(body).encode("utf-8") if body is not None else None
    request = Request(
        url,
        data=payload,
        method=method,
        headers={"Content-Type": "application/json"} if payload is not None else {},
    )
    try:
        with urlopen(request, timeout=10) as response:
            return json.load(response)
    except HTTPError as error:
        raise RuntimeError(f"HTTP {error.code} for {url}: {error.read().decode('utf-8')}") from error


class PeopleWebApp:
    def __init__(self, database: Path):
        self.memories = MemoryStore(database)
        self.people = PeopleStore(database)
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), create_handler(self.memories, people_store=self.people)
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.people.close()
        self.memories.close()


async def verify_mcp(database: Path, ada_id: int, grace_id: int, ada_memory: int, grace_memory: int) -> None:
    environment = os.environ.copy()
    environment["MEMORY_HUB_DB"] = str(database)
    parameters = StdioServerParameters(
        command=str(CLI),
        args=["--db", str(database), "mcp"],
        env=environment,
    )

    def result_json(result: object) -> object:
        return json.loads(result.content[0].text)

    async with stdio_client(parameters) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            found = result_json(await session.call_tool("people_find", {"query": "Countess"}))
            assert [person["id"] for person in found] == [ada_id]
            ada = result_json(await session.call_tool("person", {"person_id": ada_id}))
            grace = result_json(await session.call_tool("person", {"person_id": grace_id}))
            alias_page = result_json(await session.call_tool("person_lookup", {"name": "Countess"}))
            assert alias_page["id"] == ada_id
            assert [item["id"] for item in ada["linked_memories"] if item["id"] == ada_memory]
            assert [item["id"] for item in grace["linked_memories"] if item["id"] == grace_memory]
            assert all(item["source_ref"]["href"] == f"/records/{item['id']}" for item in ada["memories"])
            assert all(item["source_ref"]["href"] == f"/records/{item['id']}" for item in grace["memories"])
            note = result_json(await session.call_tool(
                "person_note",
                {"person_id": ada_id, "content": "Send the revised launch checklist."},
            ))
            assert note["note"]["source_memory"]["record_type"] == "person"
            assert note["note"]["source_ref"]["href"].startswith("/records/")


def main() -> None:
    if not CLI.is_file():
        raise RuntimeError("run this smoke test in the synced project environment so memory-hub is installed")

    import tempfile

    with tempfile.TemporaryDirectory(prefix="memory-hub-people-smoke-") as directory:
        database = Path(directory) / "people.sqlite3"
        ada_memory = json_cli(
            database, "add", "Ada asked for the launch checklist by Friday.",
            "--title", "Launch checklist",
        )
        grace_memory = json_cli(
            database, "add", "Grace will review the migration plan next week.",
            "--title", "Migration review",
        )
        ada = json_cli(
            database, "people", "add", "Ada Lovelace", "--display-name", "Ada",
            "--alias", "Countess",
        )
        grace = json_cli(
            database, "people", "add", "Grace Hopper", "--display-name", "Grace",
            "--alias", "Amazing Grace",
        )
        ada_id = int(ada["id"])
        grace_id = int(grace["id"])
        run_cli(database, "people", "link", str(ada_id), str(ada_memory["id"]))
        run_cli(database, "people", "link", str(grace_id), str(grace_memory["id"]))
        ada_note = json_cli(
            database, "people", "note", str(ada_id), "Agreed to send the outline.",
            "--memory-id", str(ada_memory["id"]), "--pin",
        )
        assert ada_note["note"]["source_memory"]["record_type"] == "person"
        assert ada_note["note"]["source_ref"]["href"] == f"/records/{ada_note['note']['source_memory']['id']}"

        alias_people = json_cli(database, "people", "find", "Countess")
        assert [person["id"] for person in alias_people] == [ada_id]
        ada_cli_page = json_cli(database, "people", "show", str(ada_id))
        assert ada_memory["id"] in [item["id"] for item in ada_cli_page["linked_memories"]]
        assert all(item["source_ref"]["href"] == f"/records/{item['id']}" for item in ada_cli_page["memories"])

        alias_results = json_cli(
            database, "search", "launch checklist", "--person", "Countess",
        )
        assert [item["id"] for item in alias_results] == [ada_memory["id"]]

        app = PeopleWebApp(database)
        try:
            with urlopen(app.base + "/people", timeout=10) as response:
                assert response.status == 200
                assert "Create a person" in response.read().decode("utf-8")
            with urlopen(app.base + f"/people/{ada_id}", timeout=10) as response:
                assert "Conversations" in response.read().decode("utf-8")
            grace_api = json_request(app.base + f"/api/people/{grace_id}")
            api_note = json_request(
                app.base + f"/api/people/{grace_id}/notes",
                "POST",
                {"content": "Reviewed the migration plan together.", "memory_ids": [grace_memory["id"]]},
            )
            assert api_note["note"]["source_memory"]["record_type"] == "person"
            assert api_note["note"]["source_ref"]["href"].startswith("/records/")
            assert api_note["note"]["memories"][0]["id"] == grace_memory["id"]
            assert grace_api["display_name"] == "Grace"
        finally:
            app.close()

        # Reopening the stores and HTTP server verifies that the page data survives restart.
        app = PeopleWebApp(database)
        try:
            for person_id in (ada_id, grace_id):
                with urlopen(app.base + f"/people/{person_id}", timeout=10) as response:
                    page = response.read().decode("utf-8")
                    assert response.status == 200 and "Linked memories" in page
            ada_page = json_request(app.base + "/api/people?" + urlencode({"name": "Countess"}))
            grace_page = json_request(app.base + "/api/people?" + urlencode({"name": "Amazing Grace"}))
            assert [item["id"] for item in ada_page["linked_memories"] if item["id"] == ada_memory["id"]]
            assert [item["id"] for item in grace_page["linked_memories"] if item["id"] == grace_memory["id"]]
            assert ada_page["pinned_notes"][0]["content"] == "Agreed to send the outline."
            grace_api_note = next(
                note for note in grace_page["notes"] if note["content"] == "Reviewed the migration plan together."
            )
            assert grace_api_note["source_memory"]["record_type"] == "person"
            assert grace_api_note["source_ref"]["href"] == (
                f"/records/{grace_api_note['source_memory']['id']}"
            )
            assert [item["id"] for item in grace_api_note["memories"]] == [grace_memory["id"]]
            assert all(item["source_ref"]["href"] == f"/records/{item['id']}" for item in ada_page["memories"])
            assert all(item["source_ref"]["href"] == f"/records/{item['id']}" for item in grace_page["memories"])

            asyncio.run(verify_mcp(database, ada_id, grace_id, ada_memory["id"], grace_memory["id"]))

            run_cli(database, "people", "unlink", str(ada_id), str(ada_memory["id"]))
            unlinked = json_request(app.base + f"/api/people/{ada_id}")
            assert all(item["id"] != ada_memory["id"] for item in unlinked["linked_memories"])
            original = json_cli(database, "show", str(ada_memory["id"]))
            assert original["content"] == "Ada asked for the launch checklist by Friday."
        finally:
            app.close()

    print("People pages smoke passed against the installed CLI, SQLite, HTTP API, and MCP transport.")


if __name__ == "__main__":
    main()
