import unittest

from council_portal.db import get_connection, get_setting, set_setting
from tests.test_helpers import make_test_env


class QueryCache(unittest.TestCase):
    def setUp(self):
        self.cfg, self.app, guard = make_test_env()
        self.addCleanup(guard.cleanup)
        self.conn = get_connection(self.cfg)
        self.addCleanup(self.conn.close)

    def test_settings_read_once_and_refreshed_after_a_write(self):
        set_setting(self.conn, "demo.key", "one")
        calls = []
        self.conn._raw.set_trace_callback(calls.append)
        self.assertEqual(get_setting(self.conn, "demo.key"), "one")
        self.assertEqual(get_setting(self.conn, "other.key", "x"), "x")
        self.assertEqual(len(calls), 1)
        self.conn._raw.set_trace_callback(None)
        set_setting(self.conn, "demo.key", "two")
        self.assertEqual(get_setting(self.conn, "demo.key"), "two")


if __name__ == "__main__":
    unittest.main()
