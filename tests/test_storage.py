"""Storage API contracts and reconciliation without network credentials."""
import unittest
from unittest.mock import patch

import httpx

from council_portal.config import PortalConfig
from council_portal.db import get_connection
from council_portal.domain import normalize_youtube_url
from council_portal.security import validate_upload_file
from council_portal.services import storage
from tests.test_helpers import make_test_env


class TestStorage(unittest.TestCase):
    def test_bucket_setup_and_privacy(self):
        cfg = PortalConfig(supabase_bucket="unit")
        with patch.object(storage, "_request", side_effect=[
            httpx.Response(400, json={"statusCode": "404"}), httpx.Response(200),
            httpx.Response(200, json={"public": True}),
        ]) as api:
            storage.ensure_public_bucket(cfg, create=True)
            self.assertEqual(api.call_args_list[1].kwargs["json"], {"id": "unit", "name": "unit", "public": True})
        with patch.object(storage, "_request", return_value=httpx.Response(200, json={"public": False})):
            with self.assertRaisesRegex(ValueError, "public"):
                storage.ensure_public_bucket(cfg)

    def test_cleanup_uses_scoped_listing_and_is_repeatable(self):
        cfg, _, guard = make_test_env()
        self.addCleanup(guard.cleanup)
        conn = get_connection(cfg)
        self.addCleanup(conn.close)
        cfg.supabase_bucket = "unit"
        prefix = storage.namespace(cfg)
        objects = {"orphan.txt", "another.txt"}

        def api(config, method, route, *, json):
            if method == "POST":
                self.assertEqual(route, "object/list/unit")
                self.assertEqual(json["prefix"], prefix)
                return httpx.Response(200, json=[{"name": name, "id": name} for name in objects])
            self.assertEqual((method, route), ("DELETE", "object/unit"))
            for path in json["prefixes"]:
                self.assertTrue(path.startswith(prefix + "/"))
                objects.remove(path.split("/")[-1])
            return httpx.Response(200, json=[])

        with patch.object(storage, "_request", side_effect=api), patch.object(storage, "ensure_public_bucket"):
            self.assertEqual(storage.cleanup_storage(conn, cfg), 2)
            self.assertEqual(storage.cleanup_storage(conn, cfg), 0)

    def test_video_inputs(self):
        expected = "https://www.youtube.com/watch?v=abcdefghijk"
        for url in (expected, "https://youtu.be/abcdefghijk?t=1", "https://youtube.com/shorts/abcdefghijk"):
            self.assertEqual(normalize_youtube_url(url), expected)
        for url in ("https://youtube.com.example/watch?v=abcdefghijk", "https://example.org/file.mp4",
                    "https://youtube.com/watch", "https://youtu.be/not-an-id"):
            with self.assertRaises(ValueError):
                normalize_youtube_url(url)
        with self.assertRaises(ValueError):
            validate_upload_file("clip.mp4", b"video")
