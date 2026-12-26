"""Regression tests for Python dependency extraction."""

import pytest
from app.services.code_assistant import _extract_dependencies


@pytest.mark.parametrize(
    "module",
    ["datetime", "random", "subprocess", "sqlite3", "__future__", "xml.etree"],
)
def test_standard_library_is_not_a_dependency(module: str):
    code = f"import {module}\nfrom {module} import something\n"
    assert _extract_dependencies(code, "Python") == []


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        ("import requests, flask", ["flask", "requests"]),
        ("import os, requests", ["requests"]),
        ("import numpy as np, pandas as pd", ["numpy", "pandas"]),
        ("import google.cloud.storage", ["google"]),
        ("from sklearn.metrics import f1_score", ["sklearn"]),
        ("import requests  # http client", ["requests"]),
        ("import requests; import flask", ["requests"]),
        ("def f():\n    import requests\n", ["requests"]),
        ("import requests\r\nimport flask\r\n", ["flask", "requests"]),
    ],
)
def test_third_party_packages_are_found(code: str, expected: list[str]):
    assert _extract_dependencies(code, "Python") == expected


@pytest.mark.parametrize(
    "code",
    [
        "from . import helpers",
        "from .models import User",
        '"""\nfrom here we load the data\nimport the rows first\n"""',
    ],
)
def test_relative_imports_and_prose_are_ignored(code: str):
    assert _extract_dependencies(code, "Python") == []
