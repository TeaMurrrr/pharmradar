"""Поток досье сообщает этапы до результата и обрабатывает сбой сборки."""

import io
import json
import unittest
from unittest.mock import Mock, patch

from pharmradar.blocks.workbench.web import Handler


class ProgressTests(unittest.TestCase):
    def test_progress_precedes_result_and_error_is_streamed(self):
        for fails in (False, True):
            with self.subTest(fails=fails):
                request = Mock()
                request.wfile = io.BytesIO()
                request.server.db_path = "unused"

                def build(*args, **kwargs):
                    kwargs["progress"]("Загрузка материала 1")
                    self.assertIn(
                        "Загрузка материала 1",
                        request.wfile.getvalue().decode(),
                    )
                    if fails:
                        raise ValueError("private diagnostic")
                    return {"event_count": 1}

                with (
                    patch("pharmradar.blocks.workbench.web.connect"),
                    patch("pharmradar.blocks.workbench.web.require_drug"),
                    patch(
                        "pharmradar.blocks.workbench.web.dossier_inputs",
                        return_value={},
                    ),
                    patch(
                        "pharmradar.blocks.workbench.web.build_dossier",
                        side_effect=build,
                    ),
                ):
                    Handler.stream_dossier(request, 1, {})
                events = [
                    json.loads(line)
                    for line in request.wfile.getvalue().splitlines()
                ]
                self.assertEqual(events[0]["type"], "progress")
                self.assertEqual(
                    events[-1]["type"], "error" if fails else "result"
                )
                self.assertTrue(request.close_connection)
