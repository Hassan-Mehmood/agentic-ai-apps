"""The tools the model can call.

Each tool is a hand-written JSON schema (what the model sees) plus a plain
Python function (what actually runs). `TOOLS` ties them together by name.
Every function takes simple arguments and returns a string for the model, except
the ones that write files: they return a `Change` that needs approval first.
"""

import ast
import operator
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import files
from files import Change

# --- calculator -------------------------------------------------------------

BINARY_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
UNARY_OPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}

# Guards against expressions like 9**9**9 that would hang the program.
MAX_EXPONENT = 1000


def _evaluate(node: ast.AST) -> float:
    """Walk the parsed expression, allowing only numbers and basic arithmetic.

    This is why we don't use eval(): eval would run any Python the model wrote.
    """
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in UNARY_OPS:
        return UNARY_OPS[type(node.op)](_evaluate(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in BINARY_OPS:
        left, right = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
            raise ValueError(f"exponent too large (max {MAX_EXPONENT})")
        return BINARY_OPS[type(node.op)](left, right)
    raise ValueError("only numbers and + - * / // % ** ( ) are allowed")


def calculator(expression: str) -> str:
    try:
        result = _evaluate(ast.parse(expression.strip(), mode="eval").body)
    except ZeroDivisionError:
        return "Error: division by zero"
    except SyntaxError:
        return "Error: not a valid arithmetic expression"
    except ValueError as err:
        return f"Error: {err}"
    # Show whole-number floats (like 391.0) as integers.
    if isinstance(result, float) and result.is_integer():
        result = int(result)
    return str(result)


# --- current time -----------------------------------------------------------


def current_time(timezone: str = "") -> str:
    try:
        zone = ZoneInfo(timezone) if timezone else None
    except (ZoneInfoNotFoundError, ValueError):
        return f"Error: unknown timezone '{timezone}'. Use an IANA name like 'Asia/Karachi'."
    now = datetime.now(zone).astimezone() if zone is None else datetime.now(zone)
    label = timezone or "local time"
    return f"{now:%A, %d %B %Y, %H:%M:%S} ({label}, UTC{now:%z})"


# --- registry ---------------------------------------------------------------

SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "calculator",
            "description": (
                "Evaluate an arithmetic expression exactly. Use this for any "
                "calculation instead of working it out yourself. Supports "
                "+ - * / // % ** and parentheses."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "The expression to evaluate, for example '17 * 23'.",
                    }
                },
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "current_time",
            "description": (
                "Get the current date and time. You cannot know this yourself. "
                "Leave timezone empty for the user's local time."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "timezone": {
                        "type": "string",
                        "description": "Optional IANA timezone name, for example 'Asia/Tokyo'.",
                    }
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": (
                "List the files in the workspace folder with their sizes. "
                "Hidden folders like .venv are left out."
            ),
            "parameters": {
                "type": "object",
                "properties": {},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": (
                "Read a text file from the workspace. Long files come in pages: "
                "the result says which start_line to use for the next page."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path inside the workspace, for example 'notes.txt'.",
                    },
                    "start_line": {
                        "type": "integer",
                        "description": "Line to start from. Leave out to start at the beginning.",
                    },
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": (
                "Create a new text file in the workspace. Fails if the file already "
                "exists: use edit_file to change an existing file."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path inside the workspace, for example 'notes.txt'.",
                    },
                    "content": {
                        "type": "string",
                        "description": "The full text of the new file.",
                    },
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit_file",
            "description": (
                "Change an existing file by replacing one exact piece of text. "
                "Read the file first and copy old_text exactly as it appears."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "Path inside the workspace, for example 'notes.txt'.",
                    },
                    "old_text": {
                        "type": "string",
                        "description": "The exact text to replace. Must appear only once in the file.",
                    },
                    "new_text": {
                        "type": "string",
                        "description": "The text to put in its place.",
                    },
                },
                "required": ["path", "old_text", "new_text"],
            },
        },
    },
]

FUNCTIONS: dict[str, Callable[..., str | Change]] = {
    "calculator": calculator,
    "current_time": current_time,
    "list_files": files.list_files,
    "read_file": files.read_file,
    "write_file": files.write_file,
    "edit_file": files.edit_file,
}

# Catch schema/function drift at startup instead of as silent bad tool calls.
_schema_names = {schema["function"]["name"] for schema in SCHEMAS}
assert _schema_names == set(FUNCTIONS), (
    f"tool schemas and functions don't match: {_schema_names ^ set(FUNCTIONS)}"
)


def run_tool(name: str, arguments: dict) -> str | Change:
    """Run a tool by name. Problems come back as text so the model can react.

    A `Change` result means nothing is written yet: it needs `apply_change`.
    """
    function = FUNCTIONS.get(name)
    if function is None:
        return f"Error: unknown tool '{name}'. Available: {', '.join(FUNCTIONS)}"
    try:
        return function(**arguments)
    except TypeError as err:
        return f"Error: bad arguments for {name}: {err}"
    except ValueError as err:  # the tool refused; the message says why
        return f"Error: {err}"
    except Exception as err:  # a tool bug must not crash the agent loop
        return f"Error: {name} failed: {err}"


def apply_change(change: Change) -> str:
    """Write an approved change. Problems come back as text here too."""
    try:
        return files.apply_change(change)
    except (ValueError, OSError) as err:
        return f"Error: nothing was written: {err}"
