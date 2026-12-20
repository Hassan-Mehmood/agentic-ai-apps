# Pocket Agent

A local AI agent running on an open-source LLM on a 6 GB GPU (GTX 1660 Ti), with no paid APIs.

It starts as a plain chatbot and gains abilities in later versions: function calling, then editing files, writing code and searching the web.

## Versions

| Version | Status | What it adds |
|---------|--------|--------------|
| v1 | done | Streaming terminal chat with thinking display (no tools yet) |
| v2 | done | Function calling: a calculator and a current-time tool, in a bounded tool loop |
| v3+ | planned | Tools: file editing, code writing, web search |

## Setup

1. Install [Ollama](https://ollama.com/download) and make sure it's running (`ollama serve`, or the system service).
2. Pull the model:
   ```bash
   ollama pull qwen3.5:4b
   ```
3. Install [uv](https://docs.astral.sh/uv/). It fetches Python 3.14 and the dependencies on first run.

## Run

```bash
uv run main.py
```

Commands inside the chat: `/think [on|off]` (thinking, off by default; no argument toggles), `/clear` (new conversation), `/help`, `/exit`. Ctrl+C stops a reply mid-stream and discards that turn.

Settings live in [config.py](config.py) and can be overridden with environment variables:

| Variable | Default | Meaning |
|----------|---------|---------|
| `POCKET_MODEL` | `qwen3.5:4b` | Ollama model tag |
| `POCKET_NUM_CTX` | `8192` | Context window in tokens |
| `POCKET_THINK` | `false` | Start with thinking on |
| `POCKET_KEEP_ALIVE` | `30m` | How long Ollama keeps the model loaded |

## How it works

```
main.py   terminal UI (Rich): input, commands, live rendering of thinking, tool calls, answer
agent.py  conversation history and the tool loop, no UI code
tools.py  tool schemas (hand-written JSON) and the functions they run
llm.py    the only file that talks to Ollama; swap runtimes by rewriting this
config.py settings
```

Each turn, `agent.py` appends your message to the history and sends the whole history to the model through `llm.py`. The reply streams back as chunks of "thinking" and "content". Only the content is saved to history, so the model's earlier reasoning doesn't eat into the context window.

### Tools (v2)

If the model's reply asks for a tool, `agent.py` runs it, appends the result to the history and calls the model again. This repeats until the model answers in plain text, with a cap of 5 model calls per turn. Tool errors go back to the model as text instead of crashing the loop. A turn that doesn't finish (Ctrl+C, error, hitting the cap) is removed from the history.

| Tool | What it does |
|------|--------------|
| `calculator` | Exact arithmetic (`+ - * / // % **`, parentheses) through a safe parser, not `eval()` |
| `current_time` | Current date and time, local or in an IANA timezone like `Asia/Tokyo` |
