"""Entry point for ``python -m stalker_bot``."""
from __future__ import annotations

import os
import sys
from pathlib import Path


def _reexec_with_local_venv_if_needed() -> None:
    """Use the bundled virtualenv when the current Python lacks bale-sdk."""
    try:
        import bale  # noqa: F401
        return
    except ModuleNotFoundError:
        pass
    root = Path(__file__).resolve().parents[1]
    candidates = (
        root / ".venv" / "Scripts" / "python.exe",
        root / ".venv" / "bin" / "python",
    )
    current = Path(sys.executable).resolve()
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            if candidate.resolve() == current:
                return
            os.execv(str(candidate), [str(candidate), "-m", "stalker_bot", *sys.argv[1:]])
        except OSError:
            return


_reexec_with_local_venv_if_needed()

from .cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
