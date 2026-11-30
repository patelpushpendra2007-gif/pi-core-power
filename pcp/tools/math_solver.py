"""Calculator, Symbolic Algebra, Calculus, Statistics, and Unit Conversion Tool."""

from __future__ import annotations

import math
import statistics
from typing import Any

import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

from pcp.tools.base import BaseTool, ToolResult


_TRANSFORMATIONS = standard_transformations + (
    implicit_multiplication_application,
    convert_xor,
)

_UNIT_FACTORS: dict[str, tuple[str, float]] = {
    # Length -> meters
    "m": ("length", 1.0), "meter": ("length", 1.0), "meters": ("length", 1.0),
    "km": ("length", 1000.0), "kilometer": ("length", 1000.0), "kilometers": ("length", 1000.0),
    "cm": ("length", 0.01), "mm": ("length", 0.001),
    "mi": ("length", 1609.344), "mile": ("length", 1609.344), "miles": ("length", 1609.344),
    "ft": ("length", 0.3048), "foot": ("length", 0.3048), "feet": ("length", 0.3048),
    "in": ("length", 0.0254), "inch": ("length", 0.0254), "inches": ("length", 0.0254),
    "yd": ("length", 0.9144), "yard": ("length", 0.9144), "yards": ("length", 0.9144),
    # Mass -> grams
    "g": ("mass", 1.0), "gram": ("mass", 1.0), "grams": ("mass", 1.0),
    "kg": ("mass", 1000.0), "kilogram": ("mass", 1000.0), "kilograms": ("mass", 1000.0),
    "mg": ("mass", 0.001),
    "lb": ("mass", 453.59237), "lbs": ("mass", 453.59237), "pound": ("mass", 453.59237), "pounds": ("mass", 453.59237),
    "oz": ("mass", 28.349523125), "ounce": ("mass", 28.349523125),
    # Time -> seconds
    "s": ("time", 1.0), "sec": ("time", 1.0), "second": ("time", 1.0), "seconds": ("time", 1.0),
    "min": ("time", 60.0), "minute": ("time", 60.0), "minutes": ("time", 60.0),
    "h": ("time", 3600.0), "hr": ("time", 3600.0), "hour": ("time", 3600.0), "hours": ("time", 3600.0),
    "day": ("time", 86400.0), "days": ("time", 86400.0),
    # Data -> bytes
    "b": ("data", 1.0), "byte": ("data", 1.0), "bytes": ("data", 1.0),
    "kb": ("data", 1024.0), "mb": ("data", 1024.0 ** 2), "gb": ("data", 1024.0 ** 3), "tb": ("data", 1024.0 ** 4),
    # Speed -> m/s
    "mps": ("speed", 1.0), "m/s": ("speed", 1.0),
    "kmh": ("speed", 1000.0 / 3600.0), "km/h": ("speed", 1000.0 / 3600.0), "kph": ("speed", 1000.0 / 3600.0),
    "mph": ("speed", 1609.344 / 3600.0),
}

_SAFE_SYMPY_LOCALS = {
    "pi": sp.pi,
    "e": sp.E,
    "E": sp.E,
    "sqrt": sp.sqrt,
    "sin": sp.sin,
    "cos": sp.cos,
    "tan": sp.tan,
    "asin": sp.asin,
    "acos": sp.acos,
    "atan": sp.atan,
    "log": sp.log,
    "ln": sp.log,
    "exp": sp.exp,
    "abs": sp.Abs,
    "factorial": sp.factorial,
}


class MathSolverTool(BaseTool):
    """Evaluate expressions, solve equations, differentiate/integrate, stats, and convert units."""

    name = "math_solver"
    category = "math"
    description = (
        "Exact math solver using SymPy: evaluate arithmetic, solve algebraic equations, "
        "differentiate, integrate, simplify, compute statistics, or convert physical units."
    )
    parameters_schema = {
        "type": "object",
        "properties": {
            "mode": {
                "type": "string",
                "enum": ["evaluate", "solve", "simplify", "differentiate", "integrate", "statistics", "convert_units"],
                "default": "evaluate",
            },
            "expression": {"type": "string", "description": "Mathematical expression or equation (e.g. '2*x + 5 = 17')"},
            "variable": {"type": "string", "default": "x"},
            "values": {"type": "array", "items": {"type": "number"}, "description": "Numbers list for statistics mode"},
            "value": {"type": "number", "description": "Numeric value for unit conversion"},
            "from_unit": {"type": "string"},
            "to_unit": {"type": "string"},
        },
    }

    async def execute(
        self,
        mode: str = "evaluate",
        expression: str = "",
        variable: str = "x",
        values: list[float] | None = None,
        value: float | None = None,
        from_unit: str = "",
        to_unit: str = "",
        **_: Any,
    ) -> ToolResult:
        try:
            mode_norm = mode.lower().strip()
            if mode_norm == "convert_units":
                return self._convert_units(value, from_unit, to_unit)
            if mode_norm == "statistics":
                return self._statistics(values or [])

            if not expression.strip():
                return ToolResult(success=False, error="Mathematical expression cannot be empty.")

            # Auto-switch to solve if '=' is present in evaluate mode
            if mode_norm == "evaluate" and "=" in expression:
                mode_norm = "solve"

            var_sym = sp.Symbol(variable or "x")

            if mode_norm == "solve":
                if "=" in expression:
                    lhs_s, rhs_s = expression.split("=", 1)
                    lhs = self._parse(lhs_s)
                    rhs = self._parse(rhs_s)
                    eq = sp.Eq(lhs, rhs)
                else:
                    eq = sp.Eq(self._parse(expression), 0)
                sols = sp.solve(eq, var_sym)
                sols_str = [str(s) for s in sols]
                numeric = [self._try_float(s) for s in sols]
                return ToolResult(
                    success=True,
                    text=f"Solutions for {var_sym}: {sols_str}" + (f" (numeric: {numeric})" if any(n is not None for n in numeric) else ""),
                    data={"solutions": sols_str, "numeric": numeric, "equation": str(eq)},
                )

            expr = self._parse(expression)
            if mode_norm == "simplify":
                res = sp.simplify(expr)
                return ToolResult(success=True, text=f"Simplified: {res}", data={"result": str(res)})
            if mode_norm == "differentiate":
                res = sp.diff(expr, var_sym)
                return ToolResult(success=True, text=f"d/d{var_sym}({expr}) = {res}", data={"result": str(res)})
            if mode_norm == "integrate":
                res = sp.integrate(expr, var_sym)
                return ToolResult(success=True, text=f"∫({expr}) d{var_sym} = {res} + C", data={"result": str(res)})

            # evaluate
            exact = sp.simplify(expr)
            approx = self._try_float(exact)
            text = f"{expression} = {exact}"
            if approx is not None and str(exact) != str(approx):
                text += f" (≈ {approx:.10g})"
            return ToolResult(
                success=True,
                text=text,
                data={"exact": str(exact), "numeric": approx},
            )
        except Exception as exc:
            return ToolResult(success=False, error=f"Math solver failed: {exc}")

    @staticmethod
    def _parse(expr_str: str) -> sp.Expr:
        cleaned = expr_str.strip().replace("×", "*").replace("÷", "/")
        return parse_expr(cleaned, local_dict=_SAFE_SYMPY_LOCALS, transformations=_TRANSFORMATIONS)

    @staticmethod
    def _try_float(expr: sp.Expr) -> float | None:
        try:
            val = complex(expr.evalf())
            if abs(val.imag) < 1e-12 and math.isfinite(val.real):
                return float(val.real)
        except Exception:
            pass
        return None

    @staticmethod
    def _statistics(values: list[float]) -> ToolResult:
        if not values:
            return ToolResult(success=False, error="Provide a non-empty list of numbers for statistics.")
        nums = [float(v) for v in values]
        summary = {
            "count": len(nums),
            "sum": sum(nums),
            "mean": statistics.mean(nums),
            "median": statistics.median(nums),
            "min": min(nums),
            "max": max(nums),
            "stdev": statistics.stdev(nums) if len(nums) > 1 else 0.0,
            "variance": statistics.variance(nums) if len(nums) > 1 else 0.0,
        }
        text = (
            f"Count={summary['count']}, Mean={summary['mean']:.6g}, Median={summary['median']:.6g}, "
            f"StdDev={summary['stdev']:.6g}, Min={summary['min']}, Max={summary['max']}"
        )
        return ToolResult(success=True, text=text, data=summary)

    @staticmethod
    def _convert_units(value: float | None, from_unit: str, to_unit: str) -> ToolResult:
        if value is None:
            return ToolResult(success=False, error="Provide numeric 'value' for unit conversion.")
        u1 = from_unit.strip().lower()
        u2 = to_unit.strip().lower()

        # Temperature special handling
        temp_aliases = {"c": "c", "celsius": "c", "f": "f", "fahrenheit": "f", "k": "k", "kelvin": "k"}
        if u1 in temp_aliases and u2 in temp_aliases:
            t1, t2 = temp_aliases[u1], temp_aliases[u2]
            c = value if t1 == "c" else ((value - 32.0) * 5.0 / 9.0 if t1 == "f" else value - 273.15)
            out = c if t2 == "c" else (c * 9.0 / 5.0 + 32.0 if t2 == "f" else c + 273.15)
            return ToolResult(
                success=True,
                text=f"{value} {from_unit} = {out:.6g} {to_unit}",
                data={"value": value, "from": from_unit, "to": to_unit, "result": out},
            )

        if u1 not in _UNIT_FACTORS or u2 not in _UNIT_FACTORS:
            return ToolResult(success=False, error=f"Unsupported unit conversion: '{from_unit}' -> '{to_unit}'.")
        dim1, f1 = _UNIT_FACTORS[u1]
        dim2, f2 = _UNIT_FACTORS[u2]
        if dim1 != dim2:
            return ToolResult(success=False, error=f"Incompatible unit dimensions: {dim1} vs {dim2}.")
        out = value * f1 / f2
        return ToolResult(
            success=True,
            text=f"{value} {from_unit} = {out:.8g} {to_unit}",
            data={"value": value, "from": from_unit, "to": to_unit, "result": out},
        )
