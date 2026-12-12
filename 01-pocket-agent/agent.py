"""The agent: owns the conversation and runs one turn at a time.

It knows nothing about the terminal. The UI calls `send()` and renders the
chunks it yields, so a different interface can reuse this unchanged.
"""

from collections.abc import Iterator

import config
from llm import Chunk, stream_chat


class Agent:
    def __init__(self) -> None:
        self.think = config.THINK
        self.reset()

    def reset(self) -> None:
        """Forget the conversation, keeping only the system prompt."""
        self.messages: list[dict] = [{"role": "system", "content": config.SYSTEM_PROMPT}]

    def send(self, user_text: str) -> Iterator[Chunk]:
        """Add the user's message, stream the reply, and save it to history.

        If the caller stops early (for example on Ctrl+C), the turn is
        discarded so the history never holds a half-finished exchange.
        """
        self.messages.append({"role": "user", "content": user_text})
        answer = ""
        finished = False
        try:
            for chunk in stream_chat(self.messages, think=self.think):
                answer += chunk.content
                yield chunk
            finished = True
        finally:
            if finished:
                # Only the answer goes back into history, not the thinking.
                self.messages.append({"role": "assistant", "content": answer})
            else:
                self.messages.pop()
