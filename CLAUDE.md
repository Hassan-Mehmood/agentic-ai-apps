# Agentic AI workspace

Hobby and learning workspace for building agentic applications on open-source
LLMs.

## Layout

- Each project lives in its own numbered directory at the root:
  `01-<short-name>/`, `02-<short-name>/`, ...
- Projects are self-contained. No shared code between projects unless a
  `shared/` package is deliberately introduced later.
- Root `README.md` keeps an index of projects. Update it when a project is added
  or its status changes.

## Per-project conventions

- Python 3.14 (latest stable), managed with `uv` (`uv init`, `uv add`, `uv run`). Each project has
  its own `pyproject.toml` and `.venv`.
- Every project has:
    - `README.md`: what it does, how to run it, architecture in a few lines.
    - `DEVLOG.md`: dated entries on what was built, what broke, and what was
      learned. This is the raw material for LinkedIn posts, so write down the
      "why" and the surprises.
    - `.env.example` if any config or keys are needed. Real `.env` is never
      committed.
- Build incrementally in versions (v1 basic chatbot, v2 adds tools, ...). Tag or
  note each version in the DEVLOG so the progression can be shown.
- Keep code readable over clever. It will be shown to others.

## Hardware constraints (local inference)

- GPU: NVIDIA GTX 1660 Ti, 6 GB VRAM. RAM: 16 GB.
- Prefer models that fit in about 5 GB VRAM at 4-bit quantization (roughly 3B to
  8B parameters) and that support tool/function calling.
- Ollama is not installed yet. Ask before installing system-level software.

## Roadmap

1. Function-calling chatbot on an open-source LLM (basic chat first).
2. Later versions: tools for file editing, writing code, web search and result
   gathering.

## Working rules (this directory only)

These apply to everything inside `agentic-ai/` and nowhere else.

- **Ask before every system design decision.** Runtime, model, libraries, architecture, data formats, interfaces: anything that shapes how the system is built or is costly to change later. Present the options with pros, cons, possible future pitfalls, and what else the decision affects. A recommendation is welcome, but the user decides. Small mechanical choices (file names, formatting, cheap config defaults) don't need this.
- Record each decision and its reasoning in the project's `DEVLOG.md`.
- Tag each finished version in git as `<project>-v<N>` (for example `pocket-agent-v1`).
