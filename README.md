# bloodrouter

[![Release](https://img.shields.io/github/v/release/Wiliyantoro/bloodrouter)](https://github.com/Wiliyantoro/bloodrouter/releases)
[![CI](https://github.com/Wiliyantoro/bloodrouter/actions/workflows/ci.yml/badge.svg)](https://github.com/Wiliyantoro/bloodrouter/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Blood 0.0.30](https://img.shields.io/badge/Blood-0.0.30-red.svg)](https://github.com/anomalyco/blood/releases/tag/v0.0.30)

A small LLM gateway/router written in [Blood](https://github.com/anomalyco/blood),
the memory-safe systems language from Anomaly (makers of OpenCode).
bloodrouter is the verified LLM-gateway entry in
[awesome-blood-agents](https://github.com/yanstd888/awesome-blood-agents).

It sits on localhost in front of a local OpenAI-compatible router
(for example [9RouterX](https://github.com/yanstd888/9routerx)) and
adds what the router does not: per-key token budgets that survive
restarts, model-prefix routing across several local upstreams, and
billing-aware fallback. Your applications talk OpenAI format to
bloodrouter; bloodrouter forwards to the local router, which keeps
the real provider keys.

```
your apps/agents ──OpenAI API──▶ bloodrouter ──HTTP localhost──▶ 9RouterX ──▶ providers
                                  auth · budget · routing        provider keys stay here
```

## What it is / is not

- **Is:** a thin, auditable localhost control layer — auth keys,
  persistent budgets, prefix routing, SSE passthrough — in one
  ~900 KB native binary with no runtime dependencies.
- **Is not:** a replacement for 9RouterX or LiteLLM. It never talks
  to providers directly, never holds provider API keys, and only
  speaks plain HTTP to localhost upstreams, by design.
- **Status:** Blood is early pre-alpha (no backward compatibility
  before 1.0, ownership checker acknowledged unsound upstream,
  crypto/TLS unaudited). bloodrouter is built and tested against
  Blood 0.0.30 and hardened for contained localhost use; it is not
  production infrastructure. See [Security model](#security-model).

## Install from release (no compiler needed)

Linux x86_64 and arm64 binaries are published on the
[Releases page](https://github.com/Wiliyantoro/bloodrouter/releases).
Download the tarball for your platform plus `SHA256SUMS.txt`, verify,
extract, and run the demo:

```sh
# pick one: linux-x86_64 or linux-arm64
curl -LO https://github.com/Wiliyantoro/bloodrouter/releases/download/v0.1.0/bloodrouter-v0.1.0-linux-x86_64.tar.gz
curl -LO https://github.com/Wiliyantoro/bloodrouter/releases/download/v0.1.0/SHA256SUMS.txt
sha256sum --check --ignore-missing SHA256SUMS.txt
tar xzf bloodrouter-v0.1.0-linux-x86_64.tar.gz
cd bloodrouter-v0.1.0-linux-x86_64
bash scripts/demo.sh
```

The tarball carries the prebuilt `bloodrouter` binary, the demo
mock upstream, example configs (`examples/`, including a 9RouterX
config and a systemd unit), and these docs. No Blood toolchain or
clang is needed to run it; Python 3 and curl are only needed for
the demo script.

## Demo (no provider key)

`bash scripts/demo.sh` starts the bundled mock upstream and the
gateway on localhost, then proves, in one command:

- `GET /health` returns `ok`
- `GET /v1/models` lists `demo/default`
- a wrong key gets `401 unknown_key`
- one non-streaming chat reply (usage 7 of a 14-token budget)
- one SSE stream ending in `data: [DONE]` (usage 14/14)
- the next call gets `429 budget_exhausted`, and still does after
  the gateway restarts — the budget is persistent

No provider API key is involved anywhere in the demo.

## Quickstart: in front of 9RouterX

Copy `examples/config.9routerx.json`, adjust the upstream port and
the local key, and run:

```sh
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
`20128` is a placeholder for your router's localhost port. Provider
keys stay in that local router: bloodrouter only speaks plain HTTP
to localhost upstreams and never holds provider keys.

## Features

- **OpenAI-compatible endpoints** — `GET /health`, `GET /v1/models`,
  `POST /v1/chat/completions` (`stream:true` for SSE, otherwise JSON).
- **Prefix routing** — a request whose `model` starts with a
  configured prefix goes to that upstream, prefix stripped. Several
  upstreams can match; order in the config is the priority order.
- **SSE streaming passthrough** — incremental, first matching
  upstream, no mid-SSE fallback (a stream that started is never
  replayed to another upstream).
- **Billing-aware fallback** — non-streaming requests fall back to
  the next matching upstream only on transport failure or
  `502`/`503`/`504`, never on 4xx and never on `500`, which may
  already have billed tokens.
- **Per-key auth and budgets** — Bearer keys with token caps. A key
  at or over its cap gets `429 budget_exhausted` before any upstream
  call; unknown keys get `401`. With no keys configured, auth is off.
- **Persistent usage** — charged from `usage.total_tokens` (JSON
  usage object, or the final SSE usage chunk) and stored atomically
  in a mode-`0600` JSON file holding only SHA-256 hashes of key ids.
  A spent cap stays spent across restarts.
- **Concurrent chats** — an 8-worker pool, so slow completions run
  in parallel instead of serializing; only a bounded 64 KiB tail
  window per stream is retained while it runs, freed when it ends.
- **Hardened input handling** — auth and budget are checked before
  JSON decode; duplicate JSON object keys at any depth (escapes
  decoded, so `"model"` collides with `"\u006dodel"`) are rejected
  `400 duplicate_key` before routing; explicit caps everywhere
  (below).
- **OpenAI-shaped errors** — `401 unknown_key`, `429
  budget_exhausted`, `400 duplicate_key` / `invalid_request` /
  `invalid_model` / `unknown_model`, `502 upstream_unavailable`.
  Non-streaming replies carry an `X-Bloodrouter-Upstream` header
  naming the answering upstream; piped SSE does not.

## Configuration

Configuration is one JSON document in `BLOODROUTER_CONFIG`:

```json
{
  "upstreams": [
    {"name": "9routerx", "base": "http://127.0.0.1:20128", "models": ["rx/"]}
  ],
  "keys": [
    {"id": "change-me-local-key", "budget_tokens": 100000}
  ],
  "models": ["rx/default"]
}
```

| Field | Meaning |
|---|---|
| `upstreams[].name` | Label used in `X-Bloodrouter-Upstream` and startup errors. |
| `upstreams[].base` | Plain-HTTP localhost base URL: `http://127.0.0.1[:port][/path]` or `http://localhost[:port][/path]`. Anything else is rejected at startup (exit 2). |
| `upstreams[].models` | Model prefixes routed to this upstream; the matched prefix is stripped before forwarding. |
| `keys[].id` | Bearer key callers present as `Authorization: Bearer <id>`. |
| `keys[].budget_tokens` | Lifetime token cap for the key; usage persists across restarts. |
| `models` | Static list for `GET /v1/models`; empty falls back to `["default"]`. |

Environment variables:

| Variable | Default | Meaning |
|---|---|---|
| `BLOODROUTER_CONFIG` | `{}` | The JSON config above. Invalid JSON starts with empty config. |
| `BLOODROUTER_PORT` | `8787` | Listen port on loopback, 1–65535; invalid values exit 2 naming the variable. |
| `BLOODROUTER_BUDGET_FILE` | `bloodrouter-budget.json` | Persistent per-key usage file (atomic writes, mode `0600`, key ids stored as SHA-256 hashes). |

The caller's `Authorization` header is forwarded to the upstream,
streaming included, so a local router that expects its own key can
still see one — but bloodrouter itself never stores provider keys.

## Security model

Blood 0.0.30 was audited (compiler, stdlib, package manager,
release integrity) before v0.1.0, and bloodrouter was hardened
against the findings. The resulting posture:

- **Loopback only, both sides.** The server binds loopback;
  upstreams must be plain HTTP on `127.0.0.1`/`localhost`, enforced
  at startup with authority parsing (spoofed hosts like
  `127.0.0.1.evil.com`, userinfo, query/fragment are rejected).
  Never point it at a provider directly and never give it provider
  keys.
- **No Blood TLS.** Upstream traffic is plaintext localhost by
  design (`tls.Disabled`); provider TLS terminates in your local
  router, not in unaudited pre-alpha crypto.
- **Explicit caps, no unbounded buffers.** Request body 1 MiB
  (framework `413`), stream body 64 MiB, 64 KiB retained tail per
  stream, 8 chat workers, 64 in-flight offloads, 64 connections.
- **Auth before parse.** Key and budget checks run before JSON
  decode; duplicate JSON keys are rejected before routing because
  std.json APIs disagree on duplicate semantics.
- **Budget file hygiene.** Atomic write (temp file + durable
  commit), mode `0600`, SHA-256 key-id hashes only, never raw keys.
  Honest limit: single-process file, not a database; do not run
  concurrent bloodrouter processes against one budget file.
- **Contain it.** Run under a supervisor with a memory cap; a
  safe-code crash in pre-alpha Blood is a potential security
  incident, so restart and rotate local keys after one. Example:
  `examples/bloodrouter.service` (`MemoryMax=256M`,
  `Restart=on-failure`, sandboxing options).

## Build from source

You need Blood 0.0.30 and clang. Pin the compiler manually — do not
auto-update the build machine (`blood update` manifests are
unsigned). Download the pinned release from
https://github.com/anomalyco/blood/releases/tag/v0.0.30 and verify
the archive against its `SHA256SUMS.txt` (linux-x86_64 archive
SHA-256 `634709a5df3dcea0b6922ad6d48c426cfe92987f1457c4a13e678ab4915cf1ab`).
Scrub the build environment, because `BLOOD_CPU` is passed to clang
verbatim and `BLOOD_CC`/`LIBLLVM` select tools:

```sh
git clone https://github.com/Wiliyantoro/bloodrouter
cd bloodrouter
env -i PATH="$PATH" HOME="$HOME" blood build
bash scripts/demo.sh
```

`blood test` runs the routing, rewrite, fallback, budget, endpoint,
validation/auth, duplicate-key, and stream-tail tests (13 tests).
CI builds and tests every PR and push to main with the pinned
compiler, and re-checks weekly so a Blood release that breaks the
build is caught early. After upgrading Blood, re-run `blood check`
and `blood test` before claiming parity — pre-alpha releases break
things.

## Performance notes

Smoke-tested against a local slow mock (10 SSE chunks, 100 ms
apart): 20 concurrent streams 20/20 (median 1.004 s), 50 concurrent
streams 50/50 (median 1.006 s, max 2.073 s), all ending in `[DONE]`.
Four concurrent 5-second non-streaming completions finish together
in ~5.0 s wall on the 8-worker pool. Resident memory stayed flat at
~5 MB across 120 streams. One run each, client-threaded: a smoke
test, not a load benchmark. Details in
[docs/load-test.md](docs/load-test.md).

## Roadmap

- [x] Verified LLM-gateway entry in awesome-blood-agents
- [x] Routing, SSE streaming, auth, persistent budgets, fallback
- [x] Blood 0.0.30, audit hardening, binary releases (v0.1.0)
- [ ] Real-upstream soak test in front of 9RouterX (long streams,
      provider errors)
- [ ] Usage log / simple per-key dashboard, scheduled budget reset
- [ ] Per-key rate limiting alongside token budgets
- [ ] Direct provider TLS — only if/when Blood's crypto is audited
- [ ] Multi-process budget store — only if real demand appears

Design decisions and their history live in
[docs/DECISIONS.md](docs/DECISIONS.md). Contributions are PR-first:
branch, PR, CI green, merge on maintainer OK.

## License

MIT — see [LICENSE](LICENSE).
