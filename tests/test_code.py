"""Mistakes that can be found without running the code."""

import pytest
from pyflakes import checker, messages
import ast

from conftest import ROOT

FILES = [
    path for path in sorted(ROOT.rglob('*.py'))
    if 'data' not in path.relative_to(ROOT).parts
    and 'optional' not in path.parts
]


@pytest.mark.parametrize(
    'path', FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_no_undefined_names(path):
    tree = ast.parse(path.read_text(encoding='utf-8'), str(path))
    found = [
        str(message) for message in checker.Checker(tree).messages
        if isinstance(message, (
            messages.UndefinedName, messages.UndefinedLocal))
    ]
    assert not found, '\n'.join(found)
