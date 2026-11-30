"""Automated AST enforcement of Hexagonal Layer Isolation plus Clean Code rules."""

import ast
import sys
from pathlib import Path

BANNED_FILENAMES = {"utils.py", "helpers.py", "common.py", "misc.py"}
STDLIB_MODULES = sys.stdlib_module_names
MAX_FILE_LINES = 300


def _src_root() -> Path:
    return Path(__file__).resolve().parents[2] / "src" / "receiptflow"


def _iter_source_files() -> list[Path]:
    return sorted(_src_root().rglob("*.py"))


def _imported_roots(tree: ast.Module) -> list[str]:
    roots: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.append(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.append(node.module)
    return roots


def test_clean_code_docstrings_banned_names_line_ceiling_and_no_print() -> None:
    files = _iter_source_files()
    assert files, "Expected Python modules inside src/receiptflow"
    for path in files:
        assert path.name not in BANNED_FILENAMES, f"Banned filename detected: {path}"
        lines = path.read_text(encoding="utf-8").splitlines()
        assert len(lines) <= MAX_FILE_LINES, (
            f"File exceeds {MAX_FILE_LINES}-line ceiling ({len(lines)} lines): {path}"
        )

        tree = ast.parse("\n".join(lines), filename=str(path))
        doc = ast.get_docstring(tree)
        assert doc is not None and doc.strip(), f"Missing module docstring in {path}"
        padded = f" {doc.lower()} "
        assert " and " not in padded and " và " not in padded, (
            f"Module docstring violates single-purpose rule ('and'/'và' forbidden) in {path}"
        )

        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                assert node.func.id != "print", f"Forbidden print() call in {path}"


def test_hexagonal_dependency_direction_invariants() -> None:
    src_pkg = _src_root()

    domain_dir = src_pkg / "domain"
    if domain_dir.is_dir():
        for path in domain_dir.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for mod in _imported_roots(tree):
                top = mod.split(".")[0]
                if top == "receiptflow":
                    assert mod.startswith("receiptflow.domain"), (
                        f"Domain leaked outer import {mod} in {path}"
                    )
                else:
                    assert top in STDLIB_MODULES, (
                        f"Domain imported non-stdlib dependency {mod} in {path}"
                    )

    ports_dir = src_pkg / "ports"
    if ports_dir.is_dir():
        for path in ports_dir.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for mod in _imported_roots(tree):
                top = mod.split(".")[0]
                if top == "receiptflow":
                    assert mod.startswith(("receiptflow.domain", "receiptflow.ports")), (
                        f"Ports leaked outer import {mod} in {path}"
                    )
                else:
                    assert top in STDLIB_MODULES, f"Ports imported third-party lib {mod} in {path}"

    app_dir = src_pkg / "application"
    if app_dir.is_dir():
        for path in app_dir.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for mod in _imported_roots(tree):
                top = mod.split(".")[0]
                if top == "receiptflow":
                    assert mod.startswith(
                        (
                            "receiptflow.domain",
                            "receiptflow.ports",
                            "receiptflow.application",
                        )
                    ), f"Application leaked outer import {mod} in {path}"
                else:
                    assert top in STDLIB_MODULES, (
                        f"Application imported third-party package {mod} in {path}"
                    )

    adapters_dir = src_pkg / "adapters"
    if adapters_dir.is_dir():
        for path in adapters_dir.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for mod in _imported_roots(tree):
                if mod.startswith("receiptflow."):
                    assert mod.startswith(
                        (
                            "receiptflow.domain",
                            "receiptflow.ports",
                            "receiptflow.adapters",
                        )
                    ), f"Adapter illegally imported {mod} in {path}"

    cli_file = src_pkg / "cli.py"
    if cli_file.is_file():
        cli_tree = ast.parse(cli_file.read_text(encoding="utf-8"))
        for mod in _imported_roots(cli_tree):
            if mod.startswith("receiptflow"):
                assert mod in {
                    "receiptflow",
                    "receiptflow.bootstrap",
                    "receiptflow.operations",
                    "receiptflow.config",
                    "receiptflow.config.loader",
                }, f"CLI imported forbidden internal module {mod}"
