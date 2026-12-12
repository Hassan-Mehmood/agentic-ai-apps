"""Terminal chat interface for Pocket Agent, built with Rich."""

import re

import config
import ollama
from agent import Agent
from rich.console import Console, Group
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.text import Text

console = Console()

HELP = """\
[bold]Commands[/bold]
  /think   turn thinking on or off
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
    thinking, answer, stats = "", "", ""
    with Live(
        render("", "", agent.think),
        console=console,
        refresh_per_second=12,
        vertical_overflow="visible",
    ) as live:
        for chunk in agent.send(user_text):
            thinking += chunk.thinking
            answer += chunk.content
            live.update(render(thinking, answer, agent.think))
            if chunk.done and chunk.seconds:
                stats = (
                    f"{chunk.tokens} tokens · {chunk.tokens / chunk.seconds:.1f} tok/s"
                )
    if stats:
        console.print(Text(stats, style="dim"))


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
        if user_text == "/think":
            agent.think = not agent.think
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
