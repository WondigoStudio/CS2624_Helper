"""python -m unittest tests.test_pikachu   (SQLite, no network)"""

import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "t.db")
os.environ["WEBAPP_URL"] = "https://bot.example"
os.environ.pop("DATABASE_URL", None)

from homework_bot import db, pikachu  # noqa: E402
from homework_bot.webapp import make_server  # noqa: E402


class PikachuFeed(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init_db()
        db.add_lesson(1, 0, "09:00", "ads", "C1.3.234L")
        db.add_lesson(2, 1, "10:00", "calc1", "чужая")
        cls.task = db.add_task(0, "ads", "Лаба 5", "2027-01-05", "23:59", description="<b>a</b> &lt;x&gt;", description_html=True)
        cls.other = db.add_task(0, "ads", "Сделано", "2027-01-05")
        db.mark_done(cls.other, 1)
        cls.server = make_server(0)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def ask(self, key=None):
        req = urllib.request.Request(f"http://127.0.0.1:{self.server.server_address[1]}{pikachu.PATH}")
        if key:
            req.add_header("Authorization", f"Bearer {key}")
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def test_feed(self):
        address, key = pikachu.new_code(1).split("#")
        self.assertEqual(address, "https://bot.example")
        code, data = self.ask(key)
        self.assertEqual(code, 200)
        self.assertEqual([(x["weekday"], x["time"], x["subject"]) for x in data["lessons"]], [(0, "09:00", "ADS")])
        self.assertTrue(data["lessons"][0]["end"] > "09:00")
        self.assertEqual([(t["title"], t["description"]) for t in data["tasks"]], [("Лаба 5", "a <x>")])
        self.assertIn("2027-01-01", data["holidays"])
        self.assertTrue(any(p["kind"] == "exam" for p in data["periods"]))

    def test_keys(self):
        old = pikachu.new_code(2).split("#")[1]
        new = pikachu.new_code(2).split("#")[1]
        for bad in (None, "", "x", old, "pk_" + "a" * 43):
            self.assertEqual(self.ask(bad)[0], 401)
        self.assertEqual(self.ask(new)[0], 200)
        conn = db.db()
        self.assertNotIn(new, str([dict(r) for r in conn.execute("SELECT * FROM pika_keys")]))
        conn.close()
        self.assertTrue(db.delete_pika_key(2))
        self.assertEqual(self.ask(new)[0], 401)


if __name__ == "__main__":
    unittest.main()
