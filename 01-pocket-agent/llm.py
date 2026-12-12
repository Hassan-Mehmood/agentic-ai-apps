"""The only module that talks to Ollama.

Everything else goes through `stream_chat`, so switching runtimes later
(llama.cpp, an OpenAI-compatible server, ...) means rewriting this file only.
"""

from collections.abc import Iterator
from dataclasses import dataclass

import config
import ollama


@dataclass
class Chunk:
    """One piece of a streamed reply."""

    thinking: str = ""
    content: str = ""
    done: bool = False
    # Filled in on the final chunk only.
    tokens: int = 0
    seconds: float = 0.0


def stream_chat(messages: list[dict], think: bool) -> Iterator[Chunk]:
    """Send the conversation to the model and yield the reply as it is generated."""
    stream = ollama.chat(
        model=config.MODEL,
        messages=messages,
        stream=True,
        think=think,
        options={"num_ctx": config.NUM_CTX},
        keep_alive=config.KEEP_ALIVE,
    )
    for part in stream:
        chunk = Chunk(
            thinking=part.message.thinking or "",
            content=part.message.content or "",
            done=bool(part.done),
        )
        if part.done:
            chunk.tokens = part.eval_count or 0
            chunk.seconds = (part.eval_duration or 0) / 1e9
        yield chunk
