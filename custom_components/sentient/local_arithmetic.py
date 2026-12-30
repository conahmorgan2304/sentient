"""Exact, bounded arithmetic for an explicitly standalone English request.

No expression evaluation, private house reading, model, or action. Anything
outside the narrow grammar remains on the existing conversational route.
"""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_EVEN, localcontext
from fractions import Fraction
import re

from .focus import _CHAT_NUMBER, _CHAT_OPERAND

_NUMBERS = dict(zip(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split(),
    range(21), strict=True,
))
_EXPR = re.compile(
    rf"what(?:'s| is) (?P<a>{_CHAT_OPERAND}) (?P<op>plus|minus|times|multiplied by|divided by|[+*/×÷x-]) (?P<b>{_CHAT_OPERAND})[.!? ]*$",
    re.I,
)
_COMPACT = re.compile(
    rf"what(?:'s| is) (?P<a>{_CHAT_NUMBER})(?P<op>[+*/×÷-])(?P<b>{_CHAT_NUMBER})[.!? ]*$", re.I,
)


def answer(text: str) -> str | None:
    """Use exact rational arithmetic, stating explicitly when a decimal is rounded."""
    if not isinstance(text, str) or not (match := _EXPR.fullmatch(text.strip()) or _COMPACT.fullmatch(text.strip())):
        return None

    def operand(value):
        t = value.casefold()
        return Fraction(_NUMBERS[t]) if t in _NUMBERS else Fraction(Decimal(t))

    a, op, b = operand(match["a"]), match["op"].casefold(), operand(match["b"])
    if op in ("+", "plus"):
        result = a + b
    elif op in ("-", "minus"):
        result = a - b
    elif op in ("*", "×", "x", "times", "multiplied by"):
        result = a * b
    elif op in ("/", "÷", "divided by"):
        if b == 0:
            return "You can't divide by zero."
        result = a / b
    else:
        return None
    if result.denominator == 1:
        return f"The answer is {result.numerator}."
    with localcontext() as ctx:
        ctx.prec = 50  # bounded inputs, including a product of two nine-digit decimals
        decimal = Decimal(result.numerator) / Decimal(result.denominator)
        # More than six fractional places (including recurring decimals) is
        # pronounced as an approximation, never as an exact equality.
        shown = decimal.quantize(Decimal("0.000001"), rounding=ROUND_HALF_EVEN)
    if shown == 0 and result:
        return None  # avoid a rounded zero that sounds like the exact answer
    rendered = format(shown, "f").rstrip("0").rstrip(".")
    return f"The answer is {rendered}." if Fraction(shown) == result else f"About {rendered}."
