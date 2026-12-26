"""Terminal chat interface for Pocket Agent, built with Rich."""

import re
from contextlib import closing

import ollama
from rich.console import Console, Group
from rich.live import Live
from rich.markdown import Markdown
from rich.panel import Panel
from rich.text import Text

import config
from agent import Agent, ApprovalRequest, LimitReached, ToolCall, ToolResult
from files import Change
from llm import Chunk

console = Console()

# Warn once this much of the context window is used.
CONTEXT_WARNING = 0.8

HELP = """\
[bold]Commands[/bold]
  /think \\[on|off]   turn thinking on or off (no argument: toggle)
  /clear   start a new conversation (also ends "allow this session")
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


def visible(text: str) -> str:
    """Spell out control characters, so file content can't hide or fake terminal output."""
    return "".join(
        c if c.isprintable() or c in "\n\t" else c.encode("unicode_escape").decode()
        for c in text
    )


def shorten(text: str, limit: int) -> str:
    """Cut text for display. The model still gets all of it."""
    return (
        text if len(text) <= limit else f"{text[:limit]}... ({len(text):,} characters)"
    )


def show_change(change: Change) -> None:
    """Print a change as a coloured diff."""
    title = "new file" if change.old is None else "edit"
    console.print(Text(f"{title}: {visible(change.path)}", style="bold"))
    colors = {"+": "green", "-": "red", "@": "cyan"}
    for line in change.diff():
        console.print(Text(visible(line), style=colors.get(line[0:1], "dim")))


def ask_approval(agent: Agent) -> bool:
    """Ask about the change just shown. Ctrl+C here discards the turn as usual."""
    while True:
        try:
            reply = console.input(
                "[bold yellow]Write this? (y)es / (n)o / (a)llow this session ›[/bold yellow] "
            )
        except EOFError:
            return False
        reply = reply.strip().lower()
        if reply in ("a", "allow"):
            agent.allow_writes = True
        if reply in ("y", "yes", "a", "allow"):
            return True
        if reply in ("n", "no"):
            return False


def run_turn(agent: Agent, user_text: str) -> None:
    """Show one turn live. A turn may span several model calls with tool calls between."""
    done_parts: list = []  # finished pieces: earlier text and tool call/result lines
    thinking, answer = "", ""
    tokens, seconds, context = 0, 0.0, 0

    def view(placeholder: bool = True) -> Group:
        parts = list(done_parts)
        if thinking or answer:
            parts.append(render(thinking, answer, agent.think))
        elif placeholder:
            parts.append(Text("...", style="dim"))
        return Group(*parts)

    def start_live() -> Live:
        live = Live(
            view(), console=console, refresh_per_second=12, vertical_overflow="visible"
        )
        live.start()
        return live

    live = start_live()
    # closing() makes sure an interrupted turn is cleaned up right away.
    with closing(agent.send(user_text)) as events:
        try:
            for event in events:
                if isinstance(event, Chunk):
                    thinking += event.thinking
                    answer += event.content
                    if event.done:
                        tokens += event.tokens
                        seconds += event.seconds
                        context = event.prompt_tokens + event.tokens
                elif isinstance(event, ToolCall):
                    if thinking or answer:
                        done_parts.append(render(thinking, answer, agent.think))
                    thinking, answer = "", ""
                    args = ", ".join(
                        f"{k}={shorten(repr(v), 60)}"
                        for k, v in event.arguments.items()
                    )
                    done_parts.append(Text(f"🔧 {event.name}({args})", style="yellow"))
                elif isinstance(event, ApprovalRequest):
                    # The live display and a prompt can't share the screen, so finish
                    # this display, show the diff, and start a fresh one after it.
                    live.update(view(placeholder=False))
                    live.stop()
                    done_parts.clear()
                    show_change(event.change)
                    if event.needed:
                        event.approved = ask_approval(agent)
                    live = start_live()
                elif isinstance(event, ToolResult):
                    result = shorten(visible(event.result), 300)
                    done_parts.append(Text(f"   → {result}", style="green"))
                elif isinstance(event, LimitReached):
                    done_parts.append(
                        Text(
                            f"Stopped after {event.steps} model calls without a final answer. "
                            "That turn was discarded.",
                            style="yellow",
                        )
                    )
                    if agent.changed_files:
                        done_parts.append(Text(changed_note(agent), style="yellow"))
                live.update(view())
        finally:
            live.update(view(placeholder=False))  # drop the "..." once the turn is over
            live.stop()
    if seconds:
        used = context / config.NUM_CTX
        console.print(
            Text(
                f"{tokens} tokens · {tokens / seconds:.1f} tok/s · context {used:.0%} full",
                style="dim",
            )
        )
        if used >= CONTEXT_WARNING:
            console.print(
                "[yellow]The context is nearly full, so the model may soon forget earlier "
                "messages. Use /clear to start fresh.[/yellow]"
            )


def changed_note(agent: Agent) -> str:
    """A discarded turn is forgotten, but its file changes are not undone."""
    return f"Files it already changed stay changed: {', '.join(agent.changed_files)}"


def main() -> None:
    agent = Agent()
    console.print(
        Panel(
            f"[bold]Pocket Agent[/bold] · {config.MODEL} · context {config.NUM_CTX} · "
            f"thinking {'on' if agent.think else 'off'}\n"
            f"Files: {config.WORKSPACE}\nType /help for commands.",
            border_style="cyan",
        )
    )

    while True:
        try:
            user_text = console.input("\n[bold cyan]you ›[/bold cyan] ").strip()
        except EOFError, KeyboardInterrupt:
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
        failed = True
        try:
            run_turn(agent, user_text)
            failed = False
        except KeyboardInterrupt:
            console.print("\n[yellow]Stopped. That turn was discarded.[/yellow]")
        except ConnectionError:
            console.print(
                "[red]Can't reach Ollama. Is it running? Try `ollama serve`.[/red]"
            )
        except ollama.ResponseError as err:
            console.print(f"[red]Ollama error: {err.error}[/red]")
        if failed and agent.changed_files:
            console.print(Text(changed_note(agent), style="yellow"))


if __name__ == "__main__":
    main()
