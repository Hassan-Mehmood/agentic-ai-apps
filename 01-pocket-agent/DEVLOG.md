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

## 2026-12-20: v2 decision, first tools

- **First tools: calculator + current time.** Chosen over calculator-only, read-only file tools, and a mixed set. Both are safe and deterministic, so results are easy to verify. Two tools is the minimum to see whether the model chooses between them. The calculator also fixes a real weakness (the 17 * 23 test burned 395 tokens).
- File tools are deferred to their own version, so the path-safety and context-size questions get a proper decision instead of being rushed in.
- Pitfall to remember: the calculator must use a safe `ast`-based parser, never `eval()`.

## 2026-12-20: v2 decision, tool loop shape

- **Loop: bounded loop in `agent.py`, max 5 iterations.** Call the model; if it requests tools, run them, append results to history, call again; stop on a plain-text answer or at the cap. Chosen over single-round (can't chain tools, would be rewritten for file editing), ReAct text parsing (this 4B model already ignores format instructions, and it skips native tool calling) and agent frameworks (hide the mechanism).
- Tool errors and malformed arguments are returned to the model as tool results instead of crashing the loop.
- `agent.py` should yield events (tool call, tool result, text) so the UI can show what the model is doing.
- Pitfall to watch: a 4B model repeating the same tool call. The cap is the guard.

## 2026-12-20: v2 decision, thinking mode with tools

- **Thinking: per-session toggle (`/think on|off`), default off.** Chosen over always-off, always-on and think-only-on-first-call. Each turn now runs the model several times, so thinking cost multiplies (7 vs 395 tokens in the v1 test). Default off keeps the loop fast on the 1660 Ti, and the toggle lets us compare tool-call quality with thinking on and off on the same prompts.
- Test cases for v2 should be run in both modes and note which was on.
- Pitfall to watch: with thinking off, the model may answer from memory instead of calling the calculator.

## 2026-12-20: v2 decision, tool registry

- **Registry: hand-written JSON schema + function per tool, collected in a `TOOLS` mapping in `tools.py`.** Chosen over passing bare functions to the `ollama` library (hides the schema), a `@tool` decorator (introspection code to explain and maintain) and tool classes (boilerplate for two tools). Hand-written descriptions can be tuned for a small model, and the mechanism stays visible.
- Guard against the main pitfall (schema and function drifting apart): a startup check that every schema name has a matching function.
- Revisit with a decorator or tool classes when the tool count grows (file-editing version).
- Tool safety (confirmation or sandbox pattern) is deferred to the file-tools version. Calculator and time are read-only and safe.

## 2026-12-20: v2, function calling

Built from the decisions above: `tools.py` (calculator, current time), a bounded tool loop in `agent.py` (events: chunk, tool call, tool result, limit reached), tool lines in the UI, `/think [on|off]` defaulting to off. Added `tzdata` because Windows has no system timezone database for `zoneinfo`.

**Results** (same 5 prompts, thinking off / on):
- `17 * 23`: called the calculator both times. Tokens per turn 43 vs 90; with thinking on the old v1 test took 395.
- Time in Tokyo: called `current_time` with `Asia/Tokyo` both times.
- Two-part question (`1234 * 5678` and today's date): chained both tools in separate steps, both modes. 106 vs 331 tokens.
- General knowledge ("why is the sky blue"): no tool call, correctly.
- `5 / 0`: **answered from memory in both modes, never called the calculator**, despite the system prompt saying to use it for arithmetic. Exactly the pitfall predicted. Harmless here (the answer was right), but it shows the model decides when a tool is "needed", and a tiny prompt example doesn't force it.
- Thinking on did not change which tools were chosen on these prompts, only cost 2-3x the tokens. So far the default-off decision looks right. Five prompts is a small sample, not a benchmark.
- Warm turns with tools take 2-4 s. The first call after a cold start took 97 s again (model load).

**Surprises and lessons**
- The 4B model handled native tool calling cleanly: valid arguments every time, including an optional empty `timezone` on "today's date".
- LaTeX again: the model wrote `7,\!006,\!652` in thinking-on mode. `strip_latex` now removes `\!`, `\,` and `\;`. Same lesson as v1: enforce formatting in code.
- Calculator safety is tested: `9**9**9` is refused by an exponent cap, `__import__("os")` by the AST whitelist, and `1/0` returns an error string instead of raising.
- The startup check that every schema has a function costs 3 lines and catches name drift immediately.
- Environment gotcha: in the tool sandbox here, uv could not follow its managed-Python junction (Windows error 448, "untrusted mount point"), so I verified with a scratch venv built from the real interpreter directory. The project's own `.venv` was not touched and should work in a normal terminal.

**Not done / next:** run `uv run main.py` in a normal terminal once to confirm the project `.venv` works with the new `tzdata` dependency. Open decisions for v3: file-tool scope and the confirmation/sandbox pattern for tools that change files.
