"""File tools: list, read, create and edit text files inside workspace/ only.

Reading happens straight away. `write_file` and `edit_file` don't touch the disk:
they return a `Change`, which the agent shows to the user and passes to
`apply_change` only once it is approved.

Problems are raised as ValueError; `tools.run_tool` turns them into text for the model.
"""

import difflib
import ntpath
import os
from dataclasses import dataclass
from pathlib import Path

import config

MAX_PAGE_CHARS = 6000  # about 1,500 tokens, so one read can't fill the context
MAX_FILE_BYTES = 1_000_000
MAX_LISTED = 100


@dataclass
class Change:
    """A write that hasn't happened yet. `old` is None for a new file."""

    path: str
    old: str | None
    new: str

    def diff(self) -> list[str]:
        """The change as unified diff lines, without the file name header."""
        old_lines = (self.old or "").splitlines()
        lines = list(
            difflib.unified_diff(old_lines, self.new.splitlines(), lineterm="")
        )[2:]
        # Some changes (line endings, final newline) don't show up line by line.
        return lines or [
            "(no visible line changes: empty file or whitespace at the end)"
        ]


# --- paths and text ---------------------------------------------------------


def _root() -> Path:
    config.WORKSPACE.mkdir(exist_ok=True)
    return config.WORKSPACE.resolve()


def _resolve(path: str) -> Path:
    """Turn the model's path into a real one, refusing anything outside workspace/."""
    if not isinstance(path, str) or not path.strip():
        raise ValueError("path is empty. Use a relative path like 'notes.txt'.")
    parts = path.strip().replace("\\", "/")
    # Small models often include the folder name itself: workspace/notes.txt.
    parts = parts.removeprefix("./").removeprefix("workspace/")
    # Windows device names (NUL), drive letters and alternate streams (a.txt:b).
    if parts.startswith("/") or ":" in parts or ntpath.isreserved(parts):
        raise ValueError(
            f"'{path}' is not allowed. Use a relative path like 'notes.txt'."
        )
    # resolve() follows '..' and links, so the check sees where the path really leads.
    full = (_root() / parts).resolve()
    if full == _root() or not full.is_relative_to(_root()):
        raise ValueError(f"'{path}' is not a file inside the workspace folder.")
    return full


def _name(full: Path) -> str:
    return full.relative_to(_root()).as_posix()


def _load(full: Path) -> str:
    """Read a text file without converting its line endings."""
    if not full.is_file():
        raise ValueError(
            f"no file named '{_name(full)}'. Use list_files to see what exists."
        )
    if full.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(
            f"'{_name(full)}' is too large (over {MAX_FILE_BYTES:,} bytes)."
        )
    data = full.read_bytes()
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = "\0"
    if "\0" in text:
        raise ValueError(f"'{_name(full)}' is not a UTF-8 text file.")
    return text


def _uses_crlf(text: str) -> bool:
    """True if every line ends the Windows way. Mixed files are left as they are."""
    return "\r\n" in text and text.count("\r\n") == text.count("\n")


# --- tools ------------------------------------------------------------------


def list_files() -> str:
    found = []
    for folder, subfolders, names in os.walk(_root()):
        # Skip hidden folders: a .venv alone would fill the list with package files.
        # os.walk skips symlinked folders but follows Windows junctions, so drop those too.
        subfolders[:] = [
            s
            for s in subfolders
            if not s.startswith(".") and not Path(folder, s).is_junction()
        ]
        for name in names:
            full = Path(folder, name)
            if not full.is_symlink():
                found.append(f"{_name(full)} ({full.stat().st_size:,} bytes)")
    if not found:
        return "The workspace is empty."
    found.sort()
    if len(found) > MAX_LISTED:
        found[MAX_LISTED:] = [f"[{len(found) - MAX_LISTED} more files not shown]"]
    return "\n".join(found)


def read_file(path: str, start_line: int = 1) -> str:
    """Return one page of the file, and how to get the next one."""
    full = _resolve(path)
    text = _load(full).replace("\r\n", "\n")
    if not text:
        return f"{_name(full)} is empty."
    lines = text.removesuffix("\n").split("\n")
    start = int(start_line)
    if not 1 <= start <= len(lines):
        raise ValueError(f"start_line must be between 1 and {len(lines)}.")

    page, size = [], 0
    for line in lines[start - 1 :]:
        if page and size + len(line) + 1 > MAX_PAGE_CHARS:
            break
        page.append(line)
        size += len(line) + 1
    end = start + len(page) - 1

    # No line numbers on the lines themselves: the model would copy them into edits.
    result = f"[{_name(full)}, lines {start}-{end} of {len(lines)}]\n"
    result += "\n".join(page)[:MAX_PAGE_CHARS]
    if size > MAX_PAGE_CHARS + 1:  # only possible for a single oversized line
        result += f"\n[Line {start} is longer than one page and was cut off.]"
    if end < len(lines):
        result += (
            f"\n[More left. Call read_file with start_line={end + 1} to continue.]"
        )
    return result


def write_file(path: str, content: str) -> Change:
    full = _resolve(path)
    if not isinstance(content, str):
        raise ValueError("content must be text.")
    if full.exists():
        raise ValueError(f"'{_name(full)}' already exists. Use edit_file to change it.")
    return Change(_name(full), None, content)


def edit_file(path: str, old_text: str, new_text: str) -> Change:
    full = _resolve(path)
    if not isinstance(old_text, str) or not isinstance(new_text, str):
        raise ValueError("old_text and new_text must be text.")
    text = _load(full)
    if _uses_crlf(text):  # the model only ever sees and writes \n
        old_text = old_text.replace("\r\n", "\n").replace("\n", "\r\n")
        new_text = new_text.replace("\r\n", "\n").replace("\n", "\r\n")

    if old_text == new_text:
        raise ValueError("old_text and new_text are the same. Nothing to change.")
    if not old_text and text:
        raise ValueError("old_text is empty. Copy the exact text to replace.")
    at = text.find(old_text)
    if at == -1:
        raise ValueError(
            f"old_text was not found in '{_name(full)}'. Nothing was changed. "
            "Read the file and copy the text exactly, including spaces."
        )
    if text.rfind(old_text) != at:
        raise ValueError(
            "old_text appears more than once. Nothing was changed. "
            "Include more of the surrounding text so it matches one place."
        )
    return Change(_name(full), text, text[:at] + new_text + text[at + len(old_text) :])


def apply_change(change: Change) -> str:
    """Write an approved change to disk."""
    full = _resolve(change.path)
    data = change.new.encode("utf-8")
    if change.old is None:
        full.parent.mkdir(parents=True, exist_ok=True)
        with full.open("xb") as file:  # "x" fails rather than overwrite
            file.write(data)
        return f"Created {change.path}."
    # The file may have been changed elsewhere while the user was deciding.
    if _load(full) != change.old:
        raise ValueError(f"'{change.path}' changed in the meantime. Read it again.")
    full.write_bytes(data)
    return f"Edited {change.path}."
