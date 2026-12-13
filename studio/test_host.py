"""Isolated test server. No Codex execution is possible in browser tests."""

import threading
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import server

if __name__ == "__main__":
    (server.ROOT / "outputs").mkdir(exist_ok=True)
    with (
        TemporaryDirectory(dir=server.ROOT / "outputs") as folder,
        patch("server.logged_in", return_value=True),
        patch("media.generate", side_effect=ValueError("测试环境不调用模型")),
    ):
        server.DATA = Path(folder)
        server.PORT = 18765
        server.setup()
        threading.Thread(target=server.work, daemon=True).start()
        server.ThreadingHTTPServer(("127.0.0.1", server.PORT), server.Studio).serve_forever()
