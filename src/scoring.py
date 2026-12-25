"""Decides whether a query result answers a question, by comparing it with a
reference result rather than comparing SQL text.

What counts as the same:
  - columns can have any name and any order, and extra columns are fine (models
    often add an id), but every reference column has to be there
  - rows must match exactly, duplicates included; their order only counts when
    the question asks for one
  - because names are ignored, two columns with their labels swapped still pass, so
    questions are written to avoid pairs that could be confused
  - numbers are compared to 2 decimals, so 2328.6 equals 2328.600000000004
"""

import re
from collections import Counter


def _normalize(value):
    if isinstance(value, str):
        text = value.strip()
        # "007" and "nan" stay text; "2010" and 2010 are the same answer
        if not re.fullmatch(r"-?(0|[1-9]\d*)(\.\d+)?", text):
            return text
        value = float(text)
    if isinstance(value, (int, float)):
        return round(float(value), 2) + 0.0  # + 0.0 turns -0.0 into 0.0
    return value


def _columns(rows, width):
    return [tuple(row[i] for row in rows) for i in range(width)]


def results_match(expected, actual, ordered=False):
    """`expected` and `actual` are lists of rows."""
    expected = [[_normalize(v) for v in row] for row in expected]
    actual = [[_normalize(v) for v in row] for row in actual]
    if len(expected) != len(actual):
        return False
    if not expected:
        return True

    want = _columns(expected, len(expected[0]))
    have = _columns(actual, len(actual[0]))

    def same(a, b):
        return a == b if ordered else Counter(a) == Counter(b)

    # which actual columns could stand in for each reference column
    candidates = [[i for i, column in enumerate(have) if same(w, column)] for w in want]
    if not all(candidates):
        return False

    # columns can match one by one while the rows pair them up wrongly, so check whole rows
    def search(chosen):
        if len(chosen) == len(want):
            return same(list(zip(*want)), list(zip(*(have[i] for i in chosen))))
        return any(search(chosen + [i]) for i in candidates[len(chosen)] if i not in chosen)

    return search([])
