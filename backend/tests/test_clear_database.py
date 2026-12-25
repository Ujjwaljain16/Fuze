"""The reset script imports from the app module, which nothing else notices when it changes."""
import ast
import importlib
from pathlib import Path


def test_the_reset_script_only_imports_names_that_exist():
    tree = ast.parse((Path(__file__).parent.parent / 'clear_database.py').read_text(encoding='utf-8'))
    imports = [(node.module, alias.name) for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) for alias in node.names]
    assert ('models', 'db') in imports
    for module, name in imports:
        if (module, name) != ('run_production', 'app'):   # built on first use
            assert hasattr(importlib.import_module(module), name), f'{module}.{name}'
