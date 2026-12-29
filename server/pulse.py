"""Shared piecewise linear map between written quarters and the recorded pulse."""

from bisect import bisect_right

from .ensemble import Measure


def warp(bar: Measure, q: float, inverse: bool = False) -> float:
    """Map in quarter units, preserving the bar boundaries. Swing is handled separately."""
    if not bar.pulses:
        return q
    length = bar.quarters
    if q <= 0 or q >= length:
        return min(length, max(0.0, q))
    grid = (0.0, *bar.pulses, 1.0)
    x = q / length
    n = len(grid) - 1
    if inverse:
        j = min(bisect_right(grid, x) - 1, n - 1)
        return (j + (x - grid[j]) / (grid[j + 1] - grid[j])) * length / n
    j = min(int(x * n), n - 1)
    return (grid[j] + (x * n - j) * (grid[j + 1] - grid[j])) * length
