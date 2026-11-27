"""HTTP backend for the Coffee Rating Application."""

from __future__ import annotations

import argparse
import html
import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import Template
from typing import Any
from urllib.parse import parse_qs, quote_plus, urlparse

from db import DEFAULT_DB_PATH, add_item, get_item, increment_vote, init_db, list_items

BASE_DIR = Path(__file__).resolve().parent
TEMPLATE_PATH = BASE_DIR / "templates" / "index.html"
STATIC_DIR = BASE_DIR / "static"
MAX_FORM_BYTES = 16 * 1024
VALID_SORTS = {"votes", "name", "newest"}


def normalize_sort(raw_sort: str | None) -> str:
    """Return a validated sort key, defaulting to 'votes'."""
    if raw_sort in VALID_SORTS:
        return str(raw_sort)
    return "votes"


def render_item_card(
    item: dict[str, Any],
    rank: int,
    total_votes: int,
    current_sort: str,
    just_voted_id: int | None,
) -> str:
    """Render a single coffee item card as safe escaped HTML."""
    votes = int(item["votes"])
    share = round((votes / total_votes) * 100) if total_votes > 0 else 0
    vote_word = "vote" if votes == 1 else "votes"
    rank_class = "rank-badge rank-top" if rank == 1 and votes > 0 else "rank-badge"
    card_class = "coffee-card just-voted" if item["id"] == just_voted_id else "coffee-card"

    return (
        f'<article class="{card_class}">'
        f'  <div class="{rank_class}" aria-label="Rank {rank}">#{rank}</div>'
        f'  <div class="coffee-main">'
        f'    <div class="coffee-header">'
        f'      <h3 class="coffee-name">{html.escape(str(item["name"]))}</h3>'
        f'      <span class="tag">{html.escape(str(item["origin"]))}</span>'
        f'      <span class="tag">{html.escape(str(item["roast"]))}</span>'
        f'    </div>'
        f'    <p class="coffee-description">{html.escape(str(item["description"]))}</p>'
        f'    <div class="meter-row" aria-label="Share of total votes: {share}%">'
        f'      <div class="meter-track"><div class="meter-fill" style="width: {share}%"></div></div>'
        f'      <span class="meter-share">{share}%</span>'
        f'    </div>'
        f'  </div>'
        f'  <div class="vote-panel">'
        f'    <div class="vote-count-box">'
        f'      <span class="vote-number">{votes}</span>'
        f'      <span class="vote-label">{vote_word}</span>'
        f'    </div>'
        f'    <form action="/vote" method="post">'
        f'      <input type="hidden" name="item_id" value="{int(item["id"])}">'
        f'      <input type="hidden" name="sort" value="{html.escape(current_sort)}">'
        f'      <button type="submit" class="vote-button">Vote +1</button>'
        f'    </form>'
        f'  </div>'
        f'</article>'
    )


def build_banner(
    db_path: Path | str,
    query: dict[str, list[str]],
) -> tuple[str, int | None]:
    """Build an optional status banner and extract just_voted_id."""
    voted_raw = query.get("voted", [None])[0]
    added_name = query.get("added", [None])[0]
    error_msg = query.get("error", [None])[0]

    if error_msg:
        return (
            f'<div class="banner banner-error" role="alert">{html.escape(error_msg)}</div>',
            None,
        )

    if voted_raw and voted_raw.isdigit():
        voted_id = int(voted_raw)
        voted_item = get_item(db_path, voted_id)
        if voted_item is not None:
            return (
                '<div class="banner banner-success" role="status">'
                f'Vote recorded for <strong>{html.escape(str(voted_item["name"]))}</strong> '
                f'(now {int(voted_item["votes"])} votes).'
                "</div>",
                voted_id,
            )

    if added_name:
        return (
            '<div class="banner banner-success" role="status">'
            f'Added <strong>{html.escape(added_name)}</strong> to the coffee menu.'
            "</div>",
            None,
        )

    return "", None


def render_index_page(
    db_path: Path | str,
    query: dict[str, list[str]],
) -> str:
    """Query the database and render the full HTML page."""
    current_sort = normalize_sort(query.get("sort", [None])[0])
    items = list_items(db_path, sort_by=current_sort)
    total_votes = sum(int(item["votes"]) for item in items)

    ranked_by_votes = list_items(db_path, sort_by="votes")
    if ranked_by_votes and int(ranked_by_votes[0]["votes"]) > 0:
        top_coffee = html.escape(str(ranked_by_votes[0]["name"]))
    else:
        top_coffee = "No votes yet"

    banner_html, just_voted_id = build_banner(db_path, query)

    if items:
        items_html = "\n".join(
            render_item_card(
                item=item,
                rank=index + 1,
                total_votes=total_votes,
                current_sort=current_sort,
                just_voted_id=just_voted_id,
            )
            for index, item in enumerate(items)
        )
    else:
        items_html = '<div class="empty-state">No coffees in the database yet.</div>'

    template = Template(TEMPLATE_PATH.read_text(encoding="utf-8"))
    return template.safe_substitute(
        item_count=len(items),
        total_votes=total_votes,
        top_coffee=top_coffee,
        banner_html=banner_html,
        items_html=items_html,
        current_sort=html.escape(current_sort),
        sort_votes_active="active" if current_sort == "votes" else "",
        sort_name_active="active" if current_sort == "name" else "",
        sort_newest_active="active" if current_sort == "newest" else "",
    )


class CoffeeHTTPServer(ThreadingHTTPServer):
    """HTTP server carrying the configured SQLite database path."""

    def __init__(self, server_address: tuple[str, int], db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        super().__init__(server_address, CoffeeRequestHandler)


class CoffeeRequestHandler(BaseHTTPRequestHandler):
    """Handles HTML page rendering, static CSS, and database-backed vote updates."""

    server: CoffeeHTTPServer

    def log_message(self, format: str, *args: Any) -> None:
        """Keep server logs concise and avoid cluttering test output."""
        super().log_message(format, *args)

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            query = parse_qs(parsed.query)
            body = render_index_page(self.server.db_path, query).encode("utf-8")
            self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", body)
            return

        if parsed.path == "/health":
            payload = json.dumps({"status": "ok"}).encode("utf-8")
            self._send_bytes(HTTPStatus.OK, "application/json; charset=utf-8", payload)
            return

        if parsed.path.startswith("/static/"):
            self._serve_static(parsed.path.removeprefix("/static/"))
            return

        self._send_text(HTTPStatus.NOT_FOUND, "Not Found")

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/vote":
            self._handle_vote()
            return
        if parsed.path == "/items":
            self._handle_add_item()
            return

        self._send_text(HTTPStatus.NOT_FOUND, "Not Found")

    def _read_form_body(self) -> dict[str, list[str]] | None:
        length_header = self.headers.get("Content-Length", "0")
        try:
            content_length = int(length_header)
        except ValueError:
            self._send_text(HTTPStatus.BAD_REQUEST, "Invalid Content-Length")
            return None

        if content_length < 0 or content_length > MAX_FORM_BYTES:
            self._send_text(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Payload too large")
            return None

        raw_body = self.rfile.read(content_length).decode("utf-8", errors="replace")
        return parse_qs(raw_body, keep_blank_values=True)

    def _handle_vote(self) -> None:
        form = self._read_form_body()
        if form is None:
            return

        raw_item_id = form.get("item_id", [""])[0].strip()
        sort_by = normalize_sort(form.get("sort", ["votes"])[0])

        try:
            item_id = int(raw_item_id)
        except ValueError:
            self._send_text(HTTPStatus.BAD_REQUEST, "Invalid item_id")
            return

        updated = increment_vote(self.server.db_path, item_id)
        if updated is None:
            self._send_text(HTTPStatus.NOT_FOUND, "Coffee item not found")
            return

        if "application/json" in self.headers.get("Accept", ""):
            payload = json.dumps(updated).encode("utf-8")
            self._send_bytes(HTTPStatus.OK, "application/json; charset=utf-8", payload)
            return

        self._redirect(f"/?sort={quote_plus(sort_by)}&voted={item_id}")

    def _handle_add_item(self) -> None:
        form = self._read_form_body()
        if form is None:
            return

        sort_by = normalize_sort(form.get("sort", ["votes"])[0])
        name = form.get("name", [""])[0]
        origin = form.get("origin", [""])[0]
        roast = form.get("roast", [""])[0]
        description = form.get("description", [""])[0]

        try:
            created = add_item(
                self.server.db_path,
                name=name,
                origin=origin,
                roast=roast,
                description=description,
            )
        except ValueError as exc:
            self._redirect(
                f"/?sort={quote_plus(sort_by)}&error={quote_plus(str(exc))}"
            )
            return

        self._redirect(
            f"/?sort={quote_plus(sort_by)}&added={quote_plus(str(created['name']))}"
        )

    def _serve_static(self, rel_path: str) -> None:
        static_root = STATIC_DIR.resolve()
        target = (static_root / rel_path).resolve()
        if not target.is_relative_to(static_root) or not target.is_file():
            self._send_text(HTTPStatus.NOT_FOUND, "Static file not found")
            return

        content_type = "application/octet-stream"
        if target.suffix == ".css":
            content_type = "text/css; charset=utf-8"
        self._send_bytes(HTTPStatus.OK, content_type, target.read_bytes())

    def _redirect(self, location: str) -> None:
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send_text(self, status: HTTPStatus, message: str) -> None:
        self._send_bytes(status, "text/plain; charset=utf-8", message.encode("utf-8"))

    def _send_bytes(self, status: HTTPStatus, content_type: str, data: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


def run_server(
    host: str = "127.0.0.1",
    port: int = 8000,
    db_path: Path | str = DEFAULT_DB_PATH,
) -> None:
    """Initialize the database and run the Coffee Rating HTTP server."""
    init_db(db_path)
    server = CoffeeHTTPServer((host, port), db_path)
    print(f"Coffee Rating Application listening on http://{host}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Coffee Rating Application.")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address")
    parser.add_argument("--port", type=int, default=8000, help="Port number")
    parser.add_argument(
        "--db",
        default=str(DEFAULT_DB_PATH),
        help="Path to SQLite database file",
    )
    args = parser.parse_args()
    run_server(host=args.host, port=args.port, db_path=args.db)


if __name__ == "__main__":
    main()
