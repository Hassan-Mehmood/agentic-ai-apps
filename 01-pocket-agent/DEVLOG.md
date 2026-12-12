# Devlog

## 2026-12-12: Project created

- Named the project Pocket Agent: it runs on a 6 GB GPU (GTX 1660 Ti) with no paid APIs, and the name still fits once it has tools.
- Created the project skeleton with uv (Python 3.14).
- Next: choose the model and runtime, then build the v1 chat loop.

## 2026-12-12: Runtime and model decisions

- **Runtime: Ollama.** Chosen over llama.cpp, LM Studio and Hugging Face Transformers for the fastest path to a working v1. Its OpenAI-compatible API means we can move to llama.cpp later without rewriting the code.
- **Model: qwen3.5:4b** (about 3.4 GB at 4-bit). It has tool calling, a thinking mode that can be switched off, and leaves about 2 GB of VRAM for context on the 6 GB GTX 1660 Ti.
- Considered `deepseek-r1:8b`. Locally that is a distill (Qwen3 8B trained on R1's reasoning), not the 671B R1. At about 5.2 GB it nearly fills the GPU, thinks for a long time before each answer, and reasoning distills are known to be shaky at tool calling. Kept as a candidate for a side-by-side comparison later.

## 2026-12-12: Client library and first call

- **Client: official `ollama` Python library** (native API). Chosen for clean control over thinking (`think=`) and per-request context size (`num_ctx`). All model calls will live in one module (`llm.py`) so a runtime switch stays contained. Tool schemas will be written by hand as JSON to keep the mechanism visible.
- First call: about 104 s, nearly all of it loading the model cold. Warm calls: about 0.2 s for a short reply, about 45-48 tokens/s.
- At `num_ctx=8192` Ollama put 81% of the model on the GPU and 19% on the CPU. The desktop (browser, apps, compositor) already uses part of the 6 GB, so the model doesn't fully fit. Worth watching as the context grows.
- The 4B model ignored "in 5 words" on the first try (replied with 11). An early reminder that small models follow instructions loosely.

## 2026-12-12: v1, terminal chat

- **Interface: Rich terminal.** Chosen over plain prints, Textual and web UIs to stay light and keep the focus on the agent. Thinking shows in a dim panel above the markdown answer.
- Code split into `llm.py` (only file touching Ollama), `agent.py` (history, no UI) and `main.py` (UI), so a web UI can be added later without touching the agent.
- Only the answer goes back into history, not the thinking, so old reasoning doesn't fill the context window.
- Ctrl+C mid-reply discards the whole turn, so history never holds a half-finished exchange.
- Test: "What is 17 * 23?" with thinking on took 395 tokens at about 48 tokens/s for a one-line answer. Most of those tokens were the model reviewing its own draft ("Concise? Yes."). Thinking off: 7 tokens for a simple recall question. Thinking is expensive on small questions.
- The model wrote math in LaTeX, which the terminal can't render. Telling it not to in the system prompt didn't work: the 4B model kept using LaTeX. Fixed it in the UI instead, converting simple LaTeX to plain text before display (`strip_latex` in main.py). Lesson: with small models, enforce formatting in code, not in the prompt.
