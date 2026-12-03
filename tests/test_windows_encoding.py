"""Главная страница не зависит от системной кодировки Windows."""

import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pharmradar.blocks.workbench.web import Handler


class WindowsEncodingTests(unittest.TestCase):
    def test_homepage_reads_utf8_even_with_legacy_default(self):
        def windows_read(path, encoding=None, errors=None):
            return Path.read_bytes(path).decode(encoding or "cp1251")

        for url in ("/", "/index.html"):
            request = Mock()
            request.path = url
            with patch.object(Path, "read_text", windows_read):
                Handler.do_GET(request)
            request.json.assert_not_called()
            body, content_type = request.send_body.call_args.args
            self.assertIn("charset=utf-8", content_type)
            html = body.decode("utf-8")
            self.assertIn("Составить досье", html)
            self.assertIn('data-store="sqlite"', html)
            self.assertNotIn("<!-- historical cards -->", html)
