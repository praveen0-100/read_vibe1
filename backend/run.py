"""Development entrypoint: `python backend/run.py` (or `uvicorn app.main:app` from backend/)."""
import os
import sys
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent))

if sys.platform == "win32":
    # On Windows uvicorn's reloader restarts the worker with Ctrl+C, which reaches everything in the same console and so also
    # ends `npm run dev`. End just the worker instead.
    from uvicorn.supervisors.basereload import BaseReload, get_subprocess

    def _restart(self) -> None:
        self.process.terminate()
        self.process.join()
        self.process = get_subprocess(config=self.config, target=self.target, sockets=self.sockets)
        self.process.start()

    BaseReload.restart = _restart

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "5000")),
        reload=os.getenv("RELOAD", "1") == "1",
        app_dir=str(Path(__file__).resolve().parent),
    )
