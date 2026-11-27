# Coffee Rating Application

A Python, SQLite, HTML, and CSS web application where users browse a coffee menu and cast votes using buttons. Every vote click sends a `POST` request to the Python backend, atomically updates the item's vote count in SQLite, and re-renders the updated leaderboard.

## Project Structure

- `app.py` — Multi-threaded Python HTTP server (`http.server.ThreadingHTTPServer`), HTML rendering, and POST/Redirect/Get request handling.
- `db.py` — SQLite persistence layer (`sqlite3`) with schema initialization, default seed data, atomic vote increments, and item creation.
- `templates/index.html` — Semantic HTML5 UI template.
- `static/styles.css` — Responsive CSS styling.
- `tests/test_app.py` — Automated database unit tests and live HTTP integration tests.

## Running the Application

No external third-party packages are required (Python 3.10+ standard library only).

```powershell
python app.py
```

Then open `http://127.0.0.1:8000` in your browser.

Optional flags:

```powershell
python app.py --host 127.0.0.1 --port 8000 --db coffee_votes.db
```

## Running Tests

```powershell
python -m unittest discover -s tests -v
```
