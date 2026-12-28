# bloodrouter

LLM gateway/router server in Blood: OpenAI-compatible chat completions with SSE streaming passthrough, multi-upstream config routing, and per-key budget/usage accounting.

Built and tested against Blood 0.0.25. Blood is early pre-alpha with no backward compatibility before 1.0; re-run `blood check` and `blood test` after upgrading before claiming parity.

## Endpoints

- `GET /health` — liveness
- `GET /v1/models` — configured model list
- `POST /v1/chat/completions` — OpenAI-compatible chat completions; `stream:true` returns SSE passthrough, `stream:false` returns the upstream JSON

## Run it

Install Blood first, then:

```
export PATH="$HOME/.blood/bin:$PATH"
blood build
BLOODROUTER_PORT=8787 BLOODROUTER_CONFIG='{"upstreams":[{"name":"demo","base":"http://127.0.0.1:9099","models":["demo/"]}],"keys":[{"id":"demo-key","budget_tokens":1000}],"models":["demo/default"]}' ./bloodrouter
```

Configuration is one JSON document in `BLOODROUTER_CONFIG`:

- `upstreams`: list of `{name, base, models}`. A request whose `model` starts with an entry in `models` is routed to that upstream; the prefix is stripped before forwarding.
- `keys`: list of `{id, budget_tokens}` Bearer keys. A key at or over its budget gets `429 budget_exhausted` before any upstream call.
- `models`: static model list for `GET /v1/models`.

Non-streaming falls back to the next matching upstream on transport failure or `502`/`503`/`504`. Streaming splices the first matching upstream's SSE response. `X-Bloodrouter-Upstream` names the answering upstream in non-streaming replies only; piped SSE does not carry that header.

The caller's `Authorization` header is forwarded to the upstream, streaming included. Upstreams are plain HTTP on localhost; bloodrouter does not hold provider API keys — keys stay in the local router behind it.

Usage accounting charges `usage.total_tokens` from the upstream reply: the JSON `usage` object for non-streaming, and the stream body for `stream:true`. Per-key usage persists to the JSON file in `BLOODROUTER_BUDGET_FILE` (default `bloodrouter-budget.json`); writes are atomic (temp file plus rename via `std.sys.Fs.write_durable`). The file stores only a SHA-256 hash of the key id and its used tokens, never the raw key, and usage is reloaded at startup so a spent cap stays spent across restarts. Honest limit: this is a single-process file, not a database; concurrent bloodrouter processes are not supported.

## Concurrent streaming smoke test

Measured against a local slow mock (10 SSE chunks, 100 ms apart, threaded HTTP server) with default worker config. All streams carried SSE to `[DONE]`; no errors or timeouts:

- 20 concurrent `stream:true`: 20/20 success; client-side latency min 1.002 s, median 1.004 s, max 1.008 s.
- 50 concurrent `stream:true`: 50/50 success; latency min 1.002 s, median 1.006 s, max 2.073 s.

These numbers are one run each, client-threaded; treat them as a smoke test, not a load benchmark.

## Local E2E

```
python3 mock_upstream.py demo 9099 &
BLOODROUTER_PORT=8787 BLOODROUTER_CONFIG='{"upstreams":[{"name":"demo","base":"http://127.0.0.1:9099","models":["demo/"]}],"keys":[],"models":["demo/default"]}' ./bloodrouter &
curl -X POST 127.0.0.1:8787/v1/chat/completions -H 'Content-Type: application/json' -d '{"model":"demo/default","messages":[{"role":"user","content":"hi"}],"stream":true}'
```

## Test

`blood test` runs the routing, rewrite, fallback, budget, endpoint, validation/auth, and fallback-count tests without sockets where possible.

## License

MIT — see [LICENSE](LICENSE).

