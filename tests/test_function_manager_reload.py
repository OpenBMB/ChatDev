"""Tests for ``utils.function_manager.FunctionManager`` dynamic reloading.

Regression coverage for issue #688: ``FunctionManager`` must execute the
current on-disk Python source rather than stale timestamp-based ``.pyc``
bytecode when a tool file is edited within the same integer second and keeps
the same byte size, or when a pre-existing stale ``.pyc`` cache is present.
"""

import inspect
import os
import py_compile
from pathlib import Path

from utils.function_manager import FunctionManager


class TestFunctionManagerReload:
    def test_reload_executes_updated_source_after_same_mtime_and_size_edit(
        self, tmp_path: Path
    ) -> None:
        tool = tmp_path / "tool.py"
        tool.write_text("def value():\n    return 1\n", encoding="utf-8")
        os.utime(tool, (1700000000, 1700000000))

        # Populate __pycache__ with bytecode matching (mtime=1700000000, size=26)
        py_compile.compile(str(tool), doraise=True)

        manager = FunctionManager(tmp_path)
        assert manager.call_function("value") == 1

        # Same byte length and same integer-second mtime
        tool.write_text("def value():\n    return 2\n", encoding="utf-8")
        os.utime(tool, (1700000000, 1700000000))

        manager.reload_functions()
        assert manager.call_function("value") == 2
        assert "return 2" in inspect.getsource(manager.get_function("value"))

    def test_new_manager_ignores_preexisting_stale_pyc_cache(
        self, tmp_path: Path
    ) -> None:
        tool = tmp_path / "tool.py"
        tool.write_text("def greet():\n    return 'old'\n", encoding="utf-8")
        os.utime(tool, (1700000000, 1700000000))
        py_compile.compile(str(tool), doraise=True)

        # Overwrite with same size and timestamp without recompiling .pyc
        tool.write_text("def greet():\n    return 'new'\n", encoding="utf-8")
        os.utime(tool, (1700000000, 1700000000))

        fresh_manager = FunctionManager(tmp_path)
        assert fresh_manager.call_function("greet") == "new"

    def test_preserves_pep263_encoding_filtering_and_removed_tools(
        self, tmp_path: Path
    ) -> None:
        tool_a = tmp_path / "tool_a.py"
        tool_a.write_text(
            "# -*- coding: latin-1 -*-\n"
            "from os.path import join\n"
            "def _private():\n"
            "    return 'hidden'\n"
            "def label():\n"
            "    return 'caf\\xe9'\n",
            encoding="latin-1",
        )
        tool_b = tmp_path / "tool_b.py"
        tool_b.write_text("def transient():\n    return 42\n", encoding="utf-8")

        manager = FunctionManager(tmp_path)
        assert manager.call_function("label") == "caf\xe9"
        assert manager.call_function("transient") == 42
        assert not manager.has_function("_private")
        assert not manager.has_function("join")

        tool_b.unlink()
        manager.reload_functions()
        assert manager.has_function("label")
        assert not manager.has_function("transient")
