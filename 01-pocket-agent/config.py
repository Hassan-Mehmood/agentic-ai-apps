"""Settings for Pocket Agent. Each one can be overridden with an environment variable."""

import os

# Ollama model tag (see `ollama list`).
MODEL = os.getenv("POCKET_MODEL", "qwen3.5:4b")

# Context window in tokens. Ollama's default is far below what the model supports,
# so we set it explicitly. Bigger means more memory: on a 6 GB GPU, part of the
# model spills to the CPU as this grows.
NUM_CTX = int(os.getenv("POCKET_NUM_CTX", "8192"))

# Whether the model "thinks" before answering. Toggle at runtime with /think.
THINK = os.getenv("POCKET_THINK", "false").lower() in ("1", "true", "yes")

# How long Ollama keeps the model loaded after the last request.
KEEP_ALIVE = os.getenv("POCKET_KEEP_ALIVE", "30m")

SYSTEM_PROMPT = (
    "You are Pocket Agent, a helpful assistant running locally on the user's machine. "
    "You have tools: use the calculator for any arithmetic instead of computing it "
    "yourself, and current_time for the date or time. "
    "Answer clearly and concisely. Use markdown when it helps readability, "
    "but never LaTeX: the terminal can't render it, so write math as plain text."
)
