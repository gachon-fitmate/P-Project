import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ["LANGFUSE_TRACING_ENABLED"] = "false"
os.environ["LANGSMITH_TRACING"] = "false"
from DataBase.ui import WardrobeHandler


class FrontendAssetTests(unittest.TestCase):
    def test_serves_build_and_rejects_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "assets").mkdir()
            (root / "index.html").write_text('<div id="root"></div>')
            (root / "assets" / "app.js").write_text('console.log("React")')
            for path, status, mime in [
                ("/", 200, "text/html; charset=utf-8"),
                ("/assets/app.js", 200, "text/javascript"),
                ("/assets/../index.html", 404, "text/plain"),
                ("/assets/%2e%2e/index.html", 404, "text/plain"),
            ]:
                handler = object.__new__(WardrobeHandler)
                handler.headers = {"Host": "localhost:8501"}
                handler.path = path
                handler._send = Mock()
                with patch("DataBase.ui._FRONTEND", root):
                    handler.do_GET()
                self.assertEqual(handler._send.call_args.args[0], status)
                self.assertEqual(handler._send.call_args.args[2], mime)
