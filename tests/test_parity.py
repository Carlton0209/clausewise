"""Python and C# clause checkers must agree finding-for-finding (skipped when dotnet is absent)."""

import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.mark.skipif(shutil.which("dotnet") is None, reason="dotnet SDK not installed")
def test_python_and_csharp_checkers_agree():
    import parity_check

    diffs = parity_check.compare(parity_check.DEFAULT_FILES)
    assert diffs == []
