import os
import unittest
from unittest.mock import patch

from .local_model import LocalChat, GenerationError
from .settings import setting


class Compatibility(unittest.TestCase):
    def test_environment_precedence(self):
        for name in ("MODEL", "LOCAL_KEY"):
            with self.subTest(name=name), patch.dict(os.environ, {}, clear=True):
                self.assertIsNone(setting(name))
                os.environ["MEMORY_CORE_" + name] = "old"
                self.assertEqual(setting(name), "old")
                os.environ["EXPERIENCE_MEMORY_" + name] = "new"
                self.assertEqual(setting(name), "new")
                os.environ["EXPERIENCE_MEMORY_" + name] = ""
                self.assertEqual(setting(name), "")

    def test_local_authorization(self):
        for new, expected in ((None, "Bearer old"), ("new", "Bearer new"), ("", None)):
            with self.subTest(new=new), patch.dict(os.environ, {"MEMORY_CORE_LOCAL_KEY":"old"}, clear=True):
                if new is not None:
                    os.environ["EXPERIENCE_MEMORY_LOCAL_KEY"] = new
                with patch("learning.local_model.HTTPConnection") as conn:
                    conn.return_value.getresponse.return_value.status = 401
                    with self.assertRaises(GenerationError):
                        LocalChat(8080)("a", {}, {})
                    headers = conn.return_value.request.call_args.kwargs["headers"]
                    self.assertEqual(headers.get("Authorization"), expected)
