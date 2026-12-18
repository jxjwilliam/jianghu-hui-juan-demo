# AGENTS.md

## Shape of the repo

- Everything is one stdlib-only Python file: `app.py`. Backend, HTTP handler, and the entire HTML/CSS/JS frontend (the `PAGE` string) live there. No package manifest, tests, linter, build step, or dependencies to install.
- Run it with `python3 app.py` (or `./江湖绘卷.command`). It binds `127.0.0.1` starting at `PORT` (default `8787`), tries 20 ports, and opens the browser. `python3 -m py_compile app.py` is the quick syntax check; hit the HTTP API with `curl` for behavior checks.

## External services (all local except Seedream)

- Story/adaptation calls go to Ollama at `http://127.0.0.1:11434` (`jinyong:latest`, `qwen3.5:latest`; override with `STORY_MODEL` / `ADAPT_MODEL`). `supports_think_toggle()` passes `think=false` for reasoning models and retries without `think` on HTTP 400.
- TTS shells out to `~/my-voice/qwen3-clone-voices/qvoice` (`say yuan-zh --text ... --out ...`), serialized by `tts_lock`; roughly 20s per page. qvoice refuses to overwrite an existing output file and leaves an empty `tmp*/audio.wav` in the target directory if killed mid-run — `tts_all` skips existing WAVs unless `force` is set.
- Seedream image generation is **off by default and costs the user money**. It requires `ENABLE_SEEDREAM=1` after explicit user authorization; `VOLCENGINE_API_KEY` alone must not enable it. Keep the default off unless asked.

## Data and conventions

- `.env` and `books/` are gitignored (API key, generated user content). `.env` is loaded at import time by `load_env()`; do not commit or print secrets. `README.md` documents env vars, layout, and endpoints — update it when behavior changes.
- Book state is `books/<id>/book.json` (`title`, `pages[]` with `text`/`scene`, `created`) plus derived `story.txt` (`text|scene` per line). Any edit to pages must update both, then call `save()` (atomic `draft.tmp` → `book.json`).
- Audio (`<i>.wav`) and images (`<i>.jpg` + `<i>.prompt.txt`) are per-page files keyed by index. Editing a page's text or scene does not invalidate existing audio/images; the UI asks the user to regenerate manually.
- Jobs live only in the in-memory `jobs` dict (`/api/jobs/<id>`); restarting the server drops progress. Long operations (create, TTS, illustrations) must run through `start_job` and report progress via the `update` callback.
- The frontend interpolates book/template text with `esc()`; keep using it for anything user- or model-generated in `innerHTML` to avoid breaking/XSS. After `loadBooks()` changes, call `renderShelf()`; page navigation re-renders via `renderReader()`.
