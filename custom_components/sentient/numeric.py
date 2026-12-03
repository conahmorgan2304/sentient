"""Sensor numbers must be finite before thresholds, statistics or rounding."""
import math


def finite_float(value):
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def percentage(value, unit="%"):
    """Read a reported percentage without treating other units as percent."""
    number = finite_float(value) if unit == "%" else None
    return number if number is not None and 0 <= number <= 100 else None
