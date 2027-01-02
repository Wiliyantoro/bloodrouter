# bloodrouter

LLM gateway/router server in Blood: OpenAI-compatible chat completions with SSE streaming passthrough, multi-upstream config routing, and per-key budget/usage accounting.

Built and tested against Blood 0.0.30. Blood is early pre-alpha with no backward compatibility before 1.0; re-run `blood check` and `blood test` after upgrading before claiming parity.

## Install from release (no compiler needed)

Download the tarball for your platform from
https://github.com/Wiliyantoro/bloodrouter/releases
(`bloodrouter-<version>-linux-x86_64.tar.gz` or `-linux-arm64`),
verify it against `SHA256SUMS.txt` from the same release, then:

```
sha256sum --check SHA256SUMS.txt
tar xzf bloodrouter-<version>-linux-x86_64.tar.gz
cd bloodrouter-<version>-linux-x86_64
bash scripts/demo.sh
```

The tarball carries the prebuilt `bloodrouter` binary, the demo
mock, example configs (`examples/`, including a 9RouterX config and
a systemd unit), and these docs. No Blood toolchain or clang needed
to run it; Python 3 and curl are only needed for the demo script.

## Quickstart from source (5 minutes, no provider key)

You need Blood 0.0.30 and clang. Blood is early pre-alpha; use the
pinned release from https://github.com/anomalyco/blood/releases/tag/v0.0.30
(verify the archive against its `SHA256SUMS.txt`), put `blood` on
`PATH`, then:

```
git clone https://github.com/Wiliyantoro/bloodrouter
cd bloodrouter
blood build
bash scripts/demo.sh
```

The demo starts the bundled mock upstream and the gateway on
localhost, then proves `GET /health`, `GET /v1/models`, a wrong key
getting `401`, one non-streaming reply, one SSE stream ending in
`[DONE]`, and a per-key budget that stays spent (`429`) across a
gateway restart. No provider API key is involved.

To put bloodrouter in front of a real local OpenAI-compatible router
(for example 9RouterX), copy `examples/config.9routerx.json`, adjust
the upstream port and the local key, and run:

```
BLOODROUTER_PORT=8787 \
BLOODROUTER_CONFIG="$(cat examples/config.9routerx.json)" \
./bloodrouter
curl 127.0.0.1:8787/health
curl 127.0.0.1:8787/v1/models -H 'Authorization: Bearer change-me-local-key'
curl -X POST 127.0.0.1:8787/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer change-me-local-key' \
  -d '{"model":"rx/default","messages":[{"role":"user","content":"hi"}],"stream":true}'
```

The `rx/` prefix routes to that upstream and is stripped before
forwarding, so the upstream sees model `default`; rename the prefix
and model to whatever your local router serves. The example port
`20128` is a placeholder for your router's localhost port.
Provider keys stay in that local router: bloodrouter only speaks
plain HTTP to localhost upstreams and never holds provider keys.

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

Usage accounting charges `usage.total_tokens` from the upstream reply: the JSON `usage` object for non-streaming, and the final usage chunk for `stream:true` (only a bounded 64 KiB tail window per stream is retained while it runs, freed when it ends; stream bodies are capped at 64 MiB). Chat requests run on an 8-worker pool, so slow completions run concurrently instead of serializing; request bodies over 1 MiB get a plain framework `413`. Per-key usage persists to the JSON file in `BLOODROUTER_BUDGET_FILE` (default `bloodrouter-budget.json`); writes are atomic (temp file plus rename via `std.sys.Fs.write_durable`). The file stores only a SHA-256 hash of the key id and its used tokens, never the raw key, and usage is reloaded at startup so a spent cap stays spent across restarts. Honest limit: this is a single-process file, not a database; concurrent bloodrouter processes are not supported.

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


## Hardening (audit 2 Jan 2027)

Blood is pre-alpha and its ownership checker is acknowledged unsound
upstream, so run bloodrouter as a contained localhost sidecar:

- Bind is loopback only and upstreams must be plain HTTP on
  `127.0.0.1`/`localhost` (enforced at startup). Never point it at a
  provider directly and never give it provider keys; caller
  `Authorization` is forwarded to the local upstream only.
- Caps are explicit: request body 1 MiB (framework `413`), stream
  body 64 MiB, 64 KiB retained tail per stream, 8 chat workers,
  64 in-flight offloads, 64 connections. Excess work queues or is
  refused by the framework; there is no unbounded buffer.
- Auth and budget are checked before JSON decode, and duplicate JSON
  object keys at any depth (escapes decoded, so `"model"` collides
  with `"\u006dodel"`) are rejected `400 duplicate_key` before
  routing, because std.json APIs disagree on duplicate semantics.
- The budget file is written atomically with mode `0600`
  (`AtomicFile.create(path, 0600)` + durable commit) and stores only
  SHA-256 hashes of key ids.
- Pin the compiler manually: Blood 0.0.30 archive SHA-256
  `634709a5df3dcea0b6922ad6d48c426cfe92987f1457c4a13e678ab4915cf1ab`.
  Do not auto-update the build machine (`blood update` manifests are
  unsigned). Scrub build env before compiling, because `BLOOD_CPU`
  is passed to clang verbatim and `BLOOD_CC`/`LIBLLVM` select tools:

  ```
  env -i PATH="$PATH" HOME="$HOME" blood build
  ```

- Run under a supervisor with a memory cap; a safe-code crash is a
  potential security incident, so restart and rotate local keys
  after one. Example: `examples/bloodrouter.service`
  (`MemoryMax=256M`, `Restart=on-failure`, sandboxing options).
