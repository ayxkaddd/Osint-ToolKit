# Development

Back to the [README](../README.md).

## Project structure

- `/routes`: API route handlers and page routes
- `/services`: lookups and external integrations (`module_registry.py` lists every module, its inputs and requirements). Investigation storage is in `services/investigations/` and the plugin loader in `services/pluginkit/`, one module per area
- `/models`: Pydantic models
- `/utils`: investigation saving, stream reducers, settings, subprocess and Telegram helpers, static files (kept by version, gzipped), JSON through orjson
- `/plugins`: plugins (one folder each), the plugin SDK and `python -m plugins`
- `/templates`, `/static`: pages, per-module JS (`static/js/services/`), the shared JS (`static/js/main.js`, an ES module made of `static/js/lib/`) and the Tailwind build
- `/tests`: automated tests (`pip install -r requirements-dev.txt`, then `python -m pytest`; `ruff check .` is the lint CI runs). They run in a temporary folder with their own settings and need no network
- `/investigation_results`, `/media`: local case data (git-ignored, never commit it)
