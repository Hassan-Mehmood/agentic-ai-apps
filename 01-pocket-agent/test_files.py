"""Tests for the file tools and the approval step. No model needed.

Run with: uv run python -m unittest
"""

import io
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from rich.console import Console

import agent as agent_module
import config
import main
import tools
from agent import Agent, ApprovalRequest, LimitReached, ToolResult
from files import MAX_PAGE_CHARS, Change
from llm import Chunk


class WorkspaceTest(unittest.TestCase):
    """Gives each test its own empty workspace next to a file it must never reach."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.outside = Path(temp.name).resolve() / "outside"
        self.outside.mkdir()
        (self.outside / "secret.txt").write_text("secret")
        self.root = self.outside.parent / "workspace"
        self.root.mkdir()
        patcher = patch.object(config, "WORKSPACE", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_tool(self, name, **arguments):
        return tools.run_tool(name, arguments)

    def assertRefused(self, result, words=""):
        self.assertIsInstance(result, str)
        self.assertTrue(result.startswith("Error"), result)
        self.assertIn(words, result)


class PathTests(WorkspaceTest):
    def test_paths_outside_are_refused(self):
        bad = [
            "../outside/secret.txt",
            "..\\outside\\secret.txt",
            "a/../../outside/secret.txt",
            "workspace/../../outside/secret.txt",
            str(self.outside / "secret.txt"),
            "/etc/passwd",
            "\\\\server\\share\\x.txt",
            "C:secret.txt",
            "notes.txt:stream",
            "NUL",
            "",
            ".",
        ]
        for path in bad:
            with self.subTest(path=path):
                self.assertRefused(self.run_tool("read_file", path=path))
                self.assertRefused(self.run_tool("write_file", path=path, content="x"))
                self.assertRefused(
                    self.run_tool(
                        "edit_file", path=path, old_text="secret", new_text="x"
                    )
                )

    @unittest.skipUnless(os.name == "nt", "junctions are Windows only")
    def test_link_out_of_the_workspace_is_refused(self):
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(self.root / "link"), str(self.outside)],
            check=True,
            capture_output=True,
        )
        self.assertRefused(self.run_tool("read_file", path="link/secret.txt"))
        self.assertRefused(
            self.run_tool("write_file", path="link/new.txt", content="x")
        )
        self.assertNotIn("secret", self.run_tool("list_files"))

    def test_workspace_prefix_is_accepted(self):
        (self.root / "a.txt").write_text("hello")
        self.assertIn("hello", self.run_tool("read_file", path="workspace/a.txt"))


class ListTests(WorkspaceTest):
    def test_hidden_folders_are_skipped(self):
        for name in [".venv/lib/pkg.py", "sub/.git/config", "sub/a.txt", ".env.example"]:
            file = self.root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text("x")
        listed = [line.split(" (")[0] for line in self.run_tool("list_files").splitlines()]
        self.assertEqual(listed, [".env.example", "sub/a.txt"])


class ReadTests(WorkspaceTest):
    def test_pages_cover_the_whole_file(self):
        lines = [f"line {i} " + "x" * 50 for i in range(1, 501)]
        (self.root / "long.txt").write_text("\n".join(lines))
        seen, start = [], 1
        while start:
            result = self.run_tool("read_file", path="long.txt", start_line=start)
            self.assertLess(len(result), MAX_PAGE_CHARS + 200)
            body = result.split("\n")[1:]
            start = None
            if body[-1].startswith("[More left"):
                start = int(body.pop().split("start_line=")[1].split()[0])
            seen += body
        self.assertEqual(seen, lines)

    def test_oversized_line_is_cut_and_reading_can_go_on(self):
        (self.root / "wide.txt").write_text("x" * 20_000 + "\nend")
        result = self.run_tool("read_file", path="wide.txt")
        self.assertIn("cut off", result)
        self.assertIn("start_line=2", result)
        self.assertLess(len(result), MAX_PAGE_CHARS + 300)

    def test_binary_and_missing_files(self):
        (self.root / "b.bin").write_bytes(b"\xff\x00\x01")
        self.assertRefused(self.run_tool("read_file", path="b.bin"), "not a UTF-8")
        self.assertRefused(self.run_tool("read_file", path="no.txt"), "no file named")


class WriteTests(WorkspaceTest):
    def test_tools_only_propose(self):
        change = self.run_tool("write_file", path="sub/new.txt", content="hi")
        self.assertIsInstance(change, Change)
        self.assertEqual(list(self.root.iterdir()), [])
        tools.apply_change(change)
        self.assertEqual((self.root / "sub/new.txt").read_text(), "hi")

    def test_write_never_overwrites(self):
        change = self.run_tool("write_file", path="a.txt", content="new")
        (self.root / "a.txt").write_text("mine")
        self.assertRefused(
            self.run_tool("write_file", path="a.txt", content="x"), "exists"
        )
        self.assertRefused(tools.apply_change(change))  # appeared during the prompt
        self.assertEqual((self.root / "a.txt").read_text(), "mine")

    def test_edit_needs_exactly_one_match(self):
        (self.root / "a.txt").write_text("aaa b")
        for old, words in [
            ("zzz", "not found"),
            ("aa", "more than once"),
            ("", "empty"),
        ]:
            result = self.run_tool(
                "edit_file", path="a.txt", old_text=old, new_text="c"
            )
            self.assertRefused(result, words)

    def test_edit_keeps_windows_line_endings(self):
        (self.root / "a.txt").write_bytes(b"one\r\ntwo\r\nthree\r\n")
        change = self.run_tool(
            "edit_file", path="a.txt", old_text="one\ntwo", new_text="1\n2"
        )
        tools.apply_change(change)
        self.assertEqual((self.root / "a.txt").read_bytes(), b"1\r\n2\r\nthree\r\n")

    def test_edit_refused_if_file_changed_during_the_prompt(self):
        (self.root / "a.txt").write_text("old")
        change = self.run_tool(
            "edit_file", path="a.txt", old_text="old", new_text="new"
        )
        (self.root / "a.txt").write_text("old, and more")
        self.assertRefused(tools.apply_change(change), "meantime")
        self.assertEqual((self.root / "a.txt").read_text(), "old, and more")


def call(path):
    arguments = {"path": path, "content": "hi"}
    return [
        Chunk(tool_calls=[{"name": "write_file", "arguments": arguments}], done=True)
    ]


DONE = [Chunk(content="done", done=True)]


class ApprovalTests(WorkspaceTest):
    def model(self, *replies):
        """Replace the model with scripted replies."""
        patcher = patch.object(
            agent_module, "stream_chat", side_effect=[iter(r) for r in replies]
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        console = patch.object(main, "console", Console(file=io.StringIO()))
        console.start()
        self.addCleanup(console.stop)

    def files(self):
        return sorted(p.name for p in self.root.iterdir())

    def test_no_answer_means_no(self):
        self.model(call("a.txt"), DONE)
        events = list(Agent().send("go"))
        self.assertEqual(self.files(), [])
        results = [e.result for e in events if isinstance(e, ToolResult)]
        self.assertIn("declined", results[0])

    def test_ui_answers(self):
        self.model(call("a.txt"), call("b.txt"), call("c.txt"), call("d.txt"), DONE)
        agent = Agent()
        # Yes, no, allow; the fourth write must not ask.
        with patch.object(
            main.console, "input", side_effect=["y", "n", "what", "a"]
        ) as asked:
            main.run_turn(agent, "go")
        self.assertEqual(self.files(), ["a.txt", "c.txt", "d.txt"])
        self.assertEqual(asked.call_count, 4)
        agent.reset()
        self.assertFalse(agent.allow_writes)

    def test_interrupted_turn_reports_written_files(self):
        self.model(call("a.txt"), call("b.txt"), DONE)
        agent = Agent()
        with patch.object(main.console, "input", side_effect=["y", KeyboardInterrupt]):
            with self.assertRaises(KeyboardInterrupt):
                main.run_turn(agent, "go")
        self.assertEqual(agent.changed_files, ["a.txt"])
        self.assertEqual(self.files(), ["a.txt"])
        self.assertEqual(len(agent.messages), 1)  # only the system prompt

    def test_call_cap(self):
        self.model(*[call("a.txt") for _ in range(10)])
        events = []
        for event in Agent().send("go"):
            events.append(event)
            if isinstance(event, ApprovalRequest):
                event.approved = True
        self.assertEqual(events[-1], LimitReached(10))

    def test_hidden_characters_are_spelled_out(self):
        self.assertEqual(main.visible("a\x1b[2Kb\u202e"), "a\\x1b[2Kb\\u202e")


if __name__ == "__main__":
    unittest.main()
