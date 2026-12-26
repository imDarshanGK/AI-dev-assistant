"""Regression tests for JavaScript/TypeScript dependency extraction."""

import pytest
from app.services.code_assistant import _extract_dependencies

LANGUAGES = ["JavaScript", "TypeScript"]


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize(
    "module",
    ["fs", "node:fs", "node:fs/promises", "node:test", "assert", "zlib", "readline"],
)
def test_node_builtins_are_not_dependencies(module: str, language: str):
    code = f"import x from '{module}';\nimport '{module}';\nrequire('{module}');\n"
    assert _extract_dependencies(code, language) == []


@pytest.mark.parametrize("language", LANGUAGES)
def test_npm_packages_are_still_found(language: str):
    code = (
        "import express from 'express';\n"
        "import fs from 'node:fs';\n"
        "const cfg = require('dotenv/config');\n"
        "const local = require('./local');\n"
    )
    assert _extract_dependencies(code, language) == ["dotenv", "express"]


def test_typescript_import_equals_require():
    code = 'import express = require("express");'
    assert _extract_dependencies(code, "TypeScript") == ["express"]
