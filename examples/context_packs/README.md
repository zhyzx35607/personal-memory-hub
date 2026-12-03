# Context pack demo

From the repository root, run:

```sh
PYTHONPATH=src python -m memory_hub.context_packs demo --database .smoke/context-packs.sqlite --out .smoke/project-context.md
```

The command adds four synthetic project memories to the SQLite database, saves and edits a named context pack, reopens the database, and exports the persisted Markdown. Run it again to update and re-export the same demo pack.
