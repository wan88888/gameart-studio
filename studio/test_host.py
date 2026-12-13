"""Isolated test server. No Codex execution is possible in browser tests."""

import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import server
import webapp

if __name__ == "__main__":
    (server.ROOT / "outputs").mkdir(exist_ok=True)
    with (
        patch.dict(
            os.environ,
            {"STUDIO_TEAM": "0", "STUDIO_DATABASE_URL": "", "STUDIO_REDIS_URL": "", "STUDIO_S3_BUCKET": ""},
        ),
        TemporaryDirectory(dir=server.ROOT / "outputs") as folder,
        patch("server.logged_in", return_value=True),
        patch("media.generate", side_effect=ValueError("测试环境不调用模型")),
    ):
        server.DATA = Path(folder)
        server.PORT = 18765
        webapp.serve()
