"""Safe arithmetic: parses the expression with ast and evaluates only numbers, operators and a few functions."""

import ast
import math
import operator
import re

from .base import Tool, ToolContext, ToolError

_BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
           ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow}
_UNOPS = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS = {"sqrt": math.sqrt, "abs": abs, "round": round, "floor": math.floor, "ceil": math.ceil,
          "sin": math.sin, "cos": math.cos, "tan": math.tan, "log": math.log10, "ln": math.log,
          "log10": math.log10, "log2": math.log2, "exp": math.exp, "factorial": math.factorial,
          "min": min, "max": max}
_CONSTS = {"pi": math.pi, "e": math.e}
MAX_EXPONENT = 1000


def _prepare(expr: str) -> str:
    s = expr.strip().lower().rstrip("=?").strip()
    s = s.replace("×", "*").replace("÷", "/").replace("−", "-").replace("^", "**").replace(",", "")
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%\s*of\s*", r"(\1/100)*", s)  # 15% of 240
    s = re.sub(r"(\d+(?:\.\d+)?)\s*%(?!\s*[\d(.])", r"(\1/100)", s)  # bare percent; "7 % 3" stays modulo
    s = re.sub(r"\bx\b", "*", s)
    return s


def evaluate(expr: str) -> float | int:
    try:
        tree = ast.parse(_prepare(expr), mode="eval")
    except SyntaxError as exc:
        raise ToolError(f"not a valid expression: {expr}") from exc
    return _eval(tree.body)


def _eval(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.Name) and node.id in _CONSTS:
        return _CONSTS[node.id]
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNOPS:
        return _UNOPS[type(node.op)](_eval(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in _BINOPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > MAX_EXPONENT or abs(left) > 1e6 and right > 10):
            raise ToolError("number too large")
        try:
            return _BINOPS[type(node.op)](left, right)
        except ZeroDivisionError as exc:
            raise ToolError("division by zero") from exc
        except OverflowError as exc:
            raise ToolError("number too large") from exc
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
        args = [_eval(a) for a in node.args]
        if node.func.id == "factorial" and (not args or args[0] > 500):
            raise ToolError("number too large")
        try:
            return _FUNCS[node.func.id](*args)
        except (ValueError, TypeError) as exc:
            raise ToolError(f"{node.func.id}: {exc}") from exc
    raise ToolError("only arithmetic is supported")


def format_number(value) -> str:
    if isinstance(value, float):
        if value.is_integer() and abs(value) < 1e15:
            return f"{int(value):,}"
        return f"{value:,.10g}" if abs(value) < 1e15 else f"{value:.6e}"
    return f"{value:,}"


class Calculate(Tool):
    name = "calculate"
    description = "Evaluate an arithmetic expression exactly, e.g. '(12.5*4)/3', '15% of 240', 'sqrt(2)'."
    parameters = {"type": "object", "properties": {"expression": {"type": "string"}}, "required": ["expression"]}
    requires_confirmation = False

    def normalize(self, args: dict, ctx: ToolContext) -> dict:
        return {**args, "result": format_number(evaluate(args["expression"]))}

    def describe(self, args: dict, ctx: ToolContext) -> str:
        return f"Calculate {args['expression']}"

    def execute(self, args: dict, ctx: ToolContext) -> str:
        return f"{args['expression']} = {args['result']}"


TOOL = Calculate()
