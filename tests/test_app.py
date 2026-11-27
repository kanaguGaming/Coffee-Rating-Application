"""Automated unit and HTTP integration tests for the Coffee Rating Application."""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen

import db
from app import CoffeeHTTPServer


class NoRedirectHandler(HTTPRedirectHandler):
    """Prevent automatic redirect following when asserting 303 responses."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class DatabaseTests(unittest.TestCase):
    """Tests for SQLite schema initialization, queries, and vote updates."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test_votes.db"
        db.init_db(self.db_path)

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_init_db_seeds_items_idempotently(self) -> None:
        items = db.list_items(self.db_path)
        self.assertEqual(len(items), len(db.SEED_COFFEES))
        self.assertTrue(all(item["votes"] == 0 for item in items))

        # Re-running init_db must not duplicate rows or overwrite votes.
        db.increment_vote(self.db_path, items[0]["id"])
        db.init_db(self.db_path)
        items_after = db.list_items(self.db_path)
        self.assertEqual(len(items_after), len(db.SEED_COFFEES))
        self.assertEqual(items_after[0]["votes"], 1)

    def test_increment_vote_persists_across_reads(self) -> None:
        target = db.list_items(self.db_path)[0]
        updated_1 = db.increment_vote(self.db_path, target["id"])
        updated_2 = db.increment_vote(self.db_path, target["id"])

        self.assertIsNotNone(updated_1)
        self.assertIsNotNone(updated_2)
        self.assertEqual(updated_2["votes"], 2)

        fetched = db.get_item(self.db_path, target["id"])
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched["votes"], 2)

    def test_increment_vote_missing_item_returns_none(self) -> None:
        self.assertIsNone(db.increment_vote(self.db_path, 99999))

    def test_add_item_and_reject_invalid_or_duplicate(self) -> None:
        created = db.add_item(
            self.db_path,
            name="Kenyan AA",
            origin="Kenya",
            roast="Light Roast",
            description="Bright blackcurrant notes.",
        )
        self.assertEqual(created["name"], "Kenyan AA")
        self.assertEqual(created["votes"], 0)

        with self.assertRaises(ValueError):
            db.add_item(self.db_path, name="   ")

        with self.assertRaises(ValueError):
            db.add_item(self.db_path, name="Kenyan AA")


class HTTPIntegrationTests(unittest.TestCase):
    """End-to-end HTTP tests against a live CoffeeHTTPServer instance."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "http_votes.db"
        db.init_db(self.db_path)

        self.server = CoffeeHTTPServer(("127.0.0.1", 0), self.db_path)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp_dir.cleanup()

    def test_homepage_and_static_css_render(self) -> None:
        with urlopen(f"{self.base_url}/") as resp:
            self.assertEqual(resp.status, 200)
            html_body = resp.read().decode("utf-8")

        self.assertIn("Roast &amp; Rank", html_body)
        self.assertIn("Ethiopian Yirgacheffe", html_body)
        self.assertIn("Vote +1", html_body)

        with urlopen(f"{self.base_url}/static/styles.css") as css_resp:
            self.assertEqual(css_resp.status, 200)
            self.assertIn(".coffee-card", css_resp.read().decode("utf-8"))

    def test_post_vote_updates_database_and_renders_new_count(self) -> None:
        items = db.list_items(self.db_path)
        target_id = items[1]["id"]
        target_name = items[1]["name"]

        opener = build_opener(NoRedirectHandler)
        payload = urlencode({"item_id": str(target_id), "sort": "votes"}).encode("utf-8")
        req = Request(f"{self.base_url}/vote", data=payload, method="POST")

        with self.assertRaises(HTTPError) as ctx:
            opener.open(req)
        self.assertEqual(ctx.exception.code, 303)
        location = ctx.exception.headers["Location"]
        self.assertEqual(location, f"/?sort=votes&voted={target_id}")

        # Second click via standard redirect-following urlopen
        req2 = Request(f"{self.base_url}/vote", data=payload, method="POST")
        with urlopen(req2) as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode("utf-8")

        self.assertIn(f"Vote recorded for <strong>{target_name}</strong> (now 2 votes)", body)
        self.assertEqual(db.get_item(self.db_path, target_id)["votes"], 2)

    def test_post_vote_invalid_or_missing_id(self) -> None:
        bad_payload = urlencode({"item_id": "abc"}).encode("utf-8")
        with self.assertRaises(HTTPError) as bad_ctx:
            urlopen(Request(f"{self.base_url}/vote", data=bad_payload, method="POST"))
        self.assertEqual(bad_ctx.exception.code, 400)

        missing_payload = urlencode({"item_id": "99999"}).encode("utf-8")
        with self.assertRaises(HTTPError) as missing_ctx:
            urlopen(Request(f"{self.base_url}/vote", data=missing_payload, method="POST"))
        self.assertEqual(missing_ctx.exception.code, 404)

    def test_add_item_via_http_and_vote_on_it(self) -> None:
        payload = urlencode(
            {
                "name": "Geisha Reserve",
                "origin": "Panama",
                "roast": "Light Roast",
                "description": "Bergamot and honey.",
                "sort": "newest",
            }
        ).encode("utf-8")
        with urlopen(Request(f"{self.base_url}/items", data=payload, method="POST")) as resp:
            self.assertEqual(resp.status, 200)
            body = resp.read().decode("utf-8")

        self.assertIn("Geisha Reserve", body)
        items = db.list_items(self.db_path, sort_by="newest")
        self.assertEqual(items[0]["name"], "Geisha Reserve")

        vote_payload = urlencode({"item_id": str(items[0]["id"]), "sort": "votes"}).encode("utf-8")
        with urlopen(Request(f"{self.base_url}/vote", data=vote_payload, method="POST")) as vote_resp:
            self.assertEqual(vote_resp.status, 200)

        self.assertEqual(db.get_item(self.db_path, items[0]["id"])["votes"], 1)


if __name__ == "__main__":
    unittest.main()
