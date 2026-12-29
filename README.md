# APIForge

A local-first API testing and monitoring workspace with a browser-based UI, a mock API, an assertion engine and persistent SQLite history.

## Quick start

Requires Python 3.10+ and a modern browser. No package installation is needed.

```bash
python3 app.py
```

Open **http://127.0.0.1:8765**. To select another port, use `python3 app.py --port 9000`.

## Features (v0.1.0)

- HTTP request builder with GET, POST, PUT, PATCH, DELETE, HEAD and OPTIONS.
- Response body, HTTP status, response time and assertion outcomes.
- Assertions for expected status, maximum latency and optional response-body text.
- Recent run history stored in SQLite; request bodies, headers, response bodies and query strings are not stored in run history.
- Up to 20 recurring GET monitors with configurable intervals, pause/resume and deletion.
- Built-in mock endpoints for reproducible development without external services.

| Mock endpoint | Purpose |
| --- | --- |
| GET /mock/health | Healthy response |
| GET /mock/items | Sample JSON list |
| POST /mock/echo | Echo a synthetic JSON payload |
| GET /mock/error | Expected or unexpected 503 |
| GET /mock/slow | Simulated slow response |

Try the slow endpoint with a 100 ms assertion to see a failed check. Select the error endpoint, change the expected status to 200 and run it to see a status failure.

## Authorized external endpoints

The app binds only to 127.0.0.1, rejects unrelated Host headers and defaults to built-in mocks. If you control another API and are authorized to test it, explicitly authorize its origin at startup:

```bash
APIFORGE_ALLOWED_ORIGINS=http://127.0.0.1:9001 python3 app.py
```

Origins are exact scheme/host/port matches. Redirects and environment-based outbound proxies are disabled. The networking boundary is intended only for a single-user local development environment, not shared or public deployment. This MVP accepts only Accept, Content-Type and X-Test-Id headers; it does not support credential management. Use synthetic data. Do not enter confidential or personal data in any endpoint, request or response. Monitors cannot persist query strings, bodies or headers.

## Architecture

- Python standard-library HTTP server and outbound HTTP client.
- SQLite persistence in `data/apiforge.db`, excluded from version control.
- HTML, CSS and JavaScript interface, no third-party bundled dependencies.
- In-process monitoring loop; recurring checks require a running server and do not run while it is stopped.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## Roadmap

1. Collections and reusable test configurations.
2. JSON path assertions and schema validation.
3. OpenAPI import and export.
4. Monitor uptime summaries and latency trends.
5. Local CLI and CI integration.
6. Hardened authentication and isolation before any shared deployment.

## License

MIT. Review applicable program requirements before submitting this repository to a third-party feedback program. No eligibility, paid work or third-party approval is implied by the project.

This is a new, standalone implementation intended for personal development. The initial code was created with AI assistance and should be reviewed and maintained by the repository owner. Program feedback, where required to be human-written, must be authored independently.

For a live server smoke test, start the server in a separate terminal and run:

```bash
python3 tests/integration_check.py
```

The unit suite uses a deterministic mock HTTP transport, so it does not require network or socket permissions.
