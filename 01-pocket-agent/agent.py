"""The agent: owns the conversation and runs one turn at a time.

It knows nothing about the terminal. The UI calls `send()` and renders the
events it yields, so a different interface can reuse this unchanged.

A turn is a bounded loop: ask the model, run any tools it requests, give the
results back, and repeat until it answers in plain text.
"""

from collections.abc import Iterator
from dataclasses import dataclass

import config
import tools
from llm import Chunk, stream_chat

# The most times the model may be called in one turn. Guards against a small
# model calling the same tool over and over.
MAX_STEPS = 5


@dataclass
class ToolCall:
    """The model asked to run a tool."""

    name: str
    arguments: dict


@dataclass
class ToolResult:
    """A tool finished; this text goes back to the model."""

    name: str
    result: str


@dataclass
class LimitReached:
    """The model still wanted tools after MAX_STEPS calls; the turn was discarded."""

    steps: int


Event = Chunk | ToolCall | ToolResult | LimitReached


class Agent:
    def __init__(self) -> None:
        self.think = config.THINK
        self.reset()

    def reset(self) -> None:
        """Forget the conversation, keeping only the system prompt."""
        self.messages: list[dict] = [{"role": "system", "content": config.SYSTEM_PROMPT}]

    def send(self, user_text: str) -> Iterator[Event]:
        """Add the user's message, run the tool loop, and save the exchange to history.

        If the turn doesn't finish (Ctrl+C, an error, or the step limit), everything
        added during it is removed so the history never holds a half-finished exchange.
        """
        turn_start = len(self.messages)
        self.messages.append({"role": "user", "content": user_text})
        finished = False
        try:
            for step in range(MAX_STEPS):
                answer, calls = "", []
                for chunk in stream_chat(self.messages, think=self.think, tools=tools.SCHEMAS):
                    answer += chunk.content
                    calls += chunk.tool_calls
                    yield chunk

                # Only the answer goes into history, not the thinking.
                message = {"role": "assistant", "content": answer}
                if calls:
                    message["tool_calls"] = [
                        {"function": {"name": c["name"], "arguments": c["arguments"]}}
                        for c in calls
                    ]
                self.messages.append(message)

                if not calls:
                    finished = True
                    return
                for call in calls:
                    yield ToolCall(call["name"], call["arguments"])
                    result = tools.run_tool(call["name"], call["arguments"])
                    yield ToolResult(call["name"], result)
                    self.messages.append(
                        {"role": "tool", "tool_name": call["name"], "content": result}
                    )
            yield LimitReached(MAX_STEPS)
        finally:
            if not finished:
                del self.messages[turn_start:]
