"""General AST-sandboxed Python rule & expression evaluator tool for Application/Agent."""
from __future__ import annotations

import ast
import operator
import time
from typing import Any, Dict, List, Optional, Tuple

from Agents.HITL.Permission import Risk
from Agents.Tools.BaseTool import ToolContext, ToolOutput
from Agents.Tools.Registry import ToolRegistry


class SafePythonExpressionEvaluator:
    """AST-sandboxed expression evaluator supporting math, logic, lists, strings, and safe builtins."""

    ALLOWED_OPERATORS = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
        ast.Eq: operator.eq,
        ast.NotEq: operator.ne,
        ast.Lt: operator.lt,
        ast.LtE: operator.le,
        ast.Gt: operator.gt,
        ast.GtE: operator.ge,
        ast.And: operator.and_,
        ast.Or: operator.or_,
        ast.Not: operator.not_,
        ast.USub: operator.neg,
        ast.UAdd: operator.pos,
        ast.In: lambda x, y: x in y,
        ast.NotIn: lambda x, y: x not in y,
    }

    ALLOWED_FUNCTIONS = {
        "max": max,
        "min": min,
        "sum": sum,
        "len": len,
        "abs": abs,
        "round": round,
        "int": int,
        "float": float,
        "str": str,
        "bool": bool,
        "all": all,
        "any": any,
    }

    ALLOWED_STRING_METHODS = {"lower", "upper", "strip", "startswith", "endswith", "split"}

    def _safe_eval(self, node: ast.AST, variables: Dict[str, Any]) -> Any:
        if isinstance(node, ast.Expression):
            return self._safe_eval(node.body, variables)
        if isinstance(node, ast.Constant):
            return node.value
        if isinstance(node, ast.Name):
            if node.id in ("True", "False", "None"):
                return {"True": True, "False": False, "None": None}[node.id]
            if node.id not in variables:
                raise ValueError(f"Variable '{node.id}' not found in context")
            return variables[node.id]
        if isinstance(node, ast.List):
            return [self._safe_eval(e, variables) for e in node.elts]
        if isinstance(node, ast.Tuple):
            return tuple(self._safe_eval(e, variables) for e in node.elts)
        if isinstance(node, ast.Dict):
            return {
                self._safe_eval(k, variables): self._safe_eval(v, variables)
                for k, v in zip(node.keys, node.values)
            }
        if isinstance(node, ast.Subscript):
            container = self._safe_eval(node.value, variables)
            key = self._safe_eval(node.slice, variables)
            return container[key]
        if isinstance(node, ast.BinOp):
            op = self.ALLOWED_OPERATORS.get(type(node.op))
            if op is None:
                raise ValueError(f"Operator {type(node.op).__name__} is not allowed")
            return op(self._safe_eval(node.left, variables), self._safe_eval(node.right, variables))
        if isinstance(node, ast.UnaryOp):
            op = self.ALLOWED_OPERATORS.get(type(node.op))
            if op is None:
                raise ValueError(f"Unary operator {type(node.op).__name__} is not allowed")
            return op(self._safe_eval(node.operand, variables))
        if isinstance(node, ast.BoolOp):
            if isinstance(node.op, ast.And):
                val = True
                for v in node.values:
                    val = self._safe_eval(v, variables)
                    if not val:
                        return val
                return val
            if isinstance(node.op, ast.Or):
                val = False
                for v in node.values:
                    val = self._safe_eval(v, variables)
                    if val:
                        return val
                return val
            raise ValueError(f"BoolOp {type(node.op).__name__} is not allowed")
        if isinstance(node, ast.Compare):
            left = self._safe_eval(node.left, variables)
            for op_node, right_node in zip(node.ops, node.comparators):
                op = self.ALLOWED_OPERATORS.get(type(op_node))
                if op is None:
                    raise ValueError(f"Comparison {type(op_node).__name__} is not allowed")
                right = self._safe_eval(right_node, variables)
                if not op(left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name):
                fn = self.ALLOWED_FUNCTIONS.get(node.func.id)
                if fn is None:
                    raise ValueError(f"Function '{node.func.id}' is not allowed")
                args = [self._safe_eval(a, variables) for a in node.args]
                return fn(*args)
            if isinstance(node.func, ast.Attribute) and node.func.attr in self.ALLOWED_STRING_METHODS:
                target = self._safe_eval(node.func.value, variables)
                if not isinstance(target, str):
                    raise ValueError("Method calls are restricted to string objects")
                args = [self._safe_eval(a, variables) for a in node.args]
                return getattr(target, node.func.attr)(*args)
            raise ValueError("Unsupported function call")
        if isinstance(node, ast.IfExp):
            cond = self._safe_eval(node.test, variables)
            return self._safe_eval(node.body if cond else node.orelse, variables)
        raise ValueError(f"AST node {type(node).__name__} is not permitted")

    @staticmethod
    def _coerce_value(val: Any) -> Any:
        if isinstance(val, str):
            s = val.replace(",", "").strip()
            try:
                return float(s) if "." in s else int(s)
            except ValueError:
                return val
        if isinstance(val, list):
            return [SafePythonExpressionEvaluator._coerce_value(x) for x in val]
        return val

    def evaluate(self, expression: str, variables: Dict[str, Any]) -> Tuple[bool, Any, float]:
        t0 = time.perf_counter()
        try:
            tree = ast.parse(expression, mode="eval")
            coerced = {k: self._coerce_value(v) for k, v in (variables or {}).items()}
            res = self._safe_eval(tree, coerced)
            return True, res, (time.perf_counter() - t0) * 1000.0
        except Exception as exc:
            return False, str(exc), (time.perf_counter() - t0) * 1000.0


def safe_python_eval(ctx: ToolContext, expression: str, variables: Optional[Dict[str, Any]] = None) -> ToolOutput:
    """Safely evaluate ONE Python boolean/arithmetic expression (no statements, no assignments).

    Good for totals and ratios: "19769731 - (18353685 + 459277)" or "revenue - cost" with variables.

    Args:
        expression: A single Python expression (e.g. "cibil_score >= 700 and max(dpd) < 30"). Not a script.
        variables: Optional dictionary mapping variable names to values (numbers, strings, or lists).
    """
    ok, result, elapsed_ms = SafePythonExpressionEvaluator().evaluate(expression, variables or {})
    if not ok:
        return ToolOutput(f"ERROR: {result}", is_error=True, data={"passed": False, "error": result})
    passed = bool(result)
    status = "PASSED" if passed else "FAILED"
    return ToolOutput(
        f"{status} (result={result!r}, {elapsed_ms:.2f}ms)",
        data={"passed": passed, "result": result, "execution_time_ms": round(elapsed_ms, 2)},
    )


def register_safe_python_eval_tools(registry: ToolRegistry) -> None:
    registry.register(safe_python_eval, risk=Risk.READ)
