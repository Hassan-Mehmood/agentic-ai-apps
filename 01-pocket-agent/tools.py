"""The tools the model can call.

Each tool is a hand-written JSON schema (what the model sees) plus a plain
Python function (what actually runs). `TOOLS` ties them together by name.
Every function takes simple arguments and returns a string for the model.
"""

import ast
import operator
from collections.abc import Callable
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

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
]

FUNCTIONS: dict[str, Callable[..., str]] = {
    "calculator": calculator,
    "current_time": current_time,
}

# Catch schema/function drift at startup instead of as silent bad tool calls.
_schema_names = {schema["function"]["name"] for schema in SCHEMAS}
assert _schema_names == set(FUNCTIONS), (
    f"tool schemas and functions don't match: {_schema_names ^ set(FUNCTIONS)}"
)


def run_tool(name: str, arguments: dict) -> str:
    """Run a tool by name. Problems come back as text so the model can react."""
    function = FUNCTIONS.get(name)
    if function is None:
        return f"Error: unknown tool '{name}'. Available: {', '.join(FUNCTIONS)}"
    try:
        return function(**arguments)
    except TypeError as err:
        return f"Error: bad arguments for {name}: {err}"
    except Exception as err:  # a tool bug must not crash the agent loop
        return f"Error: {name} failed: {err}"
