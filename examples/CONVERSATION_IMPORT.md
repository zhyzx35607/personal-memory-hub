# Conversation import formats

`memory-hub import-chat preview FILE` lists conversations in either supported format. Select one or more IDs with repeated `--conversation ID` options when applying an import. ChatGPT exports that contain alternate replies expose branch IDs in preview so an apply can select the intended path.

## Normalized JSONL

Each nonblank line is one conversation object. `id` and `title` identify it, and `messages` is an ordered array. Each message has a speaker label in `role`, text in `content`, and an optional `create_time` value. Dates can be ISO 8601 strings. If a date is absent, it is left absent during import.

```jsonl
{"id":"planning","title":"Garden planning","messages":[{"role":"user","content":"Plant basil in April.","create_time":"2025-02-03T09:15:00Z"},{"role":"assistant","content":"Water it regularly."}]}
```

The importer preserves Unicode, speaker labels, message order, and available dates. Each message is kept as its own readable block in the imported memory.

## ChatGPT export

Export your ChatGPT data and pass the `conversations.json` file. The importer reads each conversation's title and message graph. When the graph contains sibling alternatives, preview shows a branch ID for each complete path. The current path is selected by default. Applying a conversation with a branch ID saves that path, including its shared preceding messages.

The synthetic files alongside this document contain no personal data. `conversations.jsonl` demonstrates multiple normalized conversations, Unicode, and genuinely missing dates. `chatgpt-export.json` demonstrates a ChatGPT conversation with two alternative final replies.

```sh
memory-hub import-chat preview examples/conversations.jsonl
memory-hub import-chat apply examples/conversations.jsonl --conversation sensor-planning
memory-hub import-chat preview examples/chatgpt-export.json
memory-hub import-chat apply examples/chatgpt-export.json --conversation chatgpt-demo-branch --branch chatgpt-demo-branch=assistant-alternative
```
