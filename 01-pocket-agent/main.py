"""Terminal chat interface for Pocket Agent, built with Rich."""

import re

import config
import ollama
from agent import Agent, LimitReached, ToolCall, ToolResult
from llm import Chunk
from rich.console import Console, Group
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.text import Text

console = Console()

HELP = """\
[bold]Commands[/bold]
  /think \\[on|off]   turn thinking on or off (no argument: toggle)
  /clear   start a new conversation
  /help    show this help
  /exit    quit (or Ctrl+D)"""


LATEX_SYMBOLS = {
    r"\times": "×",
    r"\div": "÷",
    r"\cdot": "·",
    r"\pm": "±",
    r"\le": "≤",
    r"\ge": "≥",
    r"\neq": "≠",
    r"\approx": "≈",
}


def strip_latex(text: str) -> str:
    """Turn simple LaTeX math into plain text, since the terminal can't render it.

    Small models use LaTeX even when the system prompt says not to, so we clean
    it up for display. History keeps the model's original text.
    """
    text = re.sub(r"\\frac\{([^{}]*)\}\{([^{}]*)\}", r"(\1)/(\2)", text)
    text = re.sub(r"\\(?:text|mathrm|mathbf)\{([^{}]*)\}", r"\1", text)
    for latex, symbol in LATEX_SYMBOLS.items():
        text = text.replace(latex, symbol)
    text = re.sub(r"\\[!,;]", "", text)  # LaTeX spacing like 7,\!006
    text = re.sub(r"\$\$(.+?)\$\$", r"\1", text, flags=re.DOTALL)
    text = text.replace(r"\[", "").replace(r"\]", "")
    # Inline $...$, but only when the inside looks like math, so "$5 and $10" survives.
    text = re.sub(r"\$([\d\s+\-*/=().,^×÷·±≤≥≠≈]+)\$", r"\1", text)
    return text


def render(thinking: str, answer: str, show_thinking: bool) -> Group:
    """Build what the live view shows: a dim thinking panel, then the answer."""
    parts = []
    if show_thinking and thinking:
        parts.append(
            Panel(
                Text(thinking.strip(), style="dim italic"),
                title="thinking",
                title_align="left",
                border_style="dim",
            )
        )
    if answer:
        parts.append(Markdown(strip_latex(answer)))
    elif not thinking:
        parts.append(Text("...", style="dim"))
    return Group(*parts)


def run_turn(agent: Agent, user_text: str) -> None:
    """Show one turn live. A turn may span several model calls with tool calls between."""
    done_parts: list = []  # finished pieces: earlier text and tool call/result lines
    thinking, answer = "", ""
    tokens, seconds = 0, 0.0

    def view() -> Group:
        if thinking or answer:
            current = render(thinking, answer, agent.think)
        else:
            current = Text("...", style="dim")
        return Group(*done_parts, current)

    with Live(view(), console=console, refresh_per_second=12, vertical_overflow="visible") as live:
        for event in agent.send(user_text):
            if isinstance(event, Chunk):
                thinking += event.thinking
                answer += event.content
                if event.done:
                    tokens += event.tokens
                    seconds += event.seconds
            elif isinstance(event, ToolCall):
                if thinking or answer:
                    done_parts.append(render(thinking, answer, agent.think))
                thinking, answer = "", ""
                args = ", ".join(f"{k}={v!r}" for k, v in event.arguments.items())
                done_parts.append(Text(f"🔧 {event.name}({args})", style="yellow"))
            elif isinstance(event, ToolResult):
                done_parts.append(Text(f"   → {event.result}", style="green"))
            elif isinstance(event, LimitReached):
                done_parts.append(
                    Text(
                        f"Stopped after {event.steps} model calls without a final answer. "
                        "That turn was discarded.",
                        style="yellow",
                    )
                )
            live.update(view())
        # Drop the "..." placeholder once the turn is over.
        final = [render(thinking, answer, agent.think)] if (thinking or answer) else []
        live.update(Group(*done_parts, *final))
    if seconds:
        console.print(Text(f"{tokens} tokens · {tokens / seconds:.1f} tok/s", style="dim"))


def main() -> None:
    agent = Agent()
    console.print(
        Panel(
            f"[bold]Pocket Agent[/bold] · {config.MODEL} · context {config.NUM_CTX} · "
            f"thinking {'on' if agent.think else 'off'}\nType /help for commands.",
            border_style="cyan",
        )
    )

    while True:
        try:
            user_text = console.input("\n[bold cyan]you ›[/bold cyan] ").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\nBye.")
            return

        if not user_text:
            continue
        if user_text in ("/exit", "/quit"):
            console.print("Bye.")
            return
        if user_text == "/help":
            console.print(HELP)
            continue
        if user_text == "/clear":
            agent.reset()
            console.clear()
            console.print("[dim]Conversation cleared.[/dim]")
            continue
        if user_text.split()[0] == "/think":
            argument = user_text.partition(" ")[2].strip().lower()
            if argument not in ("", "on", "off"):
                console.print("[dim]Usage: /think \\[on|off][/dim]")
                continue
            agent.think = (argument == "on") if argument else not agent.think
            console.print(f"[dim]Thinking {'on' if agent.think else 'off'}.[/dim]")
            continue

        console.print()
        try:
            run_turn(agent, user_text)
        except KeyboardInterrupt:
            console.print("\n[yellow]Stopped. That turn was discarded.[/yellow]")
        except ConnectionError:
            console.print(
                "[red]Can't reach Ollama. Is it running? Try `ollama serve`.[/red]"
            )
        except ollama.ResponseError as err:
            console.print(f"[red]Ollama error: {err.error}[/red]")


if __name__ == "__main__":
    main()
