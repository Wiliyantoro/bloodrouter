# Load test — bloodrouter — 28 Dec 2026

Concurrency and SSE behaviour measured locally with
[`tools/load_test.py`](../tools/load_test.py) against Blood 0.0.25 (pre-upgrade run; the 0.0.26 and 0.0.30 upgrades did not re-measure load).
This file ports the bloodgate load test to bloodrouter; the original
bloodgate run stays in `Wiliyantoro/bloodgate` `docs/load-test.md` and
is **not** copied here as a bloodrouter result. All numbers below are
bloodrouter only.

## Setup (honest scope)

- Upstreams: two **threaded Python SSE stubs** started by the script
  itself (a distinct implementation from the bundled single-threaded
  `mock_upstream.py`). This is still a local stub, **not a real
  provider and not 9RouterX**; no provider API keys were used.
- Each stream: 6 `chat.completion.chunk` events, 0.15 s apart
  upstream, then `data: [DONE]` (ideal spread ≈ 0.9 s).
- Gateway: `bloodrouter-bin` on 127.0.0.1, default 2 workers,
  max 64 connections / 64 in flight. Two upstreams `A`/`B` via
  `BLOODROUTER_CONFIG`; requests use models `a/load` and `b/load`,
  non-streaming result header is `X-Bloodrouter-Upstream`.
- Clients: Python threads, one HTTP connection per request, all
  requests fired at once.

## Results

|| Batch | OK | Wall | Chunk spread (first→last) | Total per request |
|| --- | --- | --- | --- | --- |
|| stream ×20 | 20/20 | 1.03 s | 0.889–0.923 s | 0.915–0.943 s |
|| stream ×50 | 50/50 | 2.52 s | 0.807–0.912 s | 0.911–2.438 s |
|| non-stream ×50 | 50/50 | 2.59 s | — | 0.053–2.527 s |

Gateway RSS: 4,668 KiB before, 5,332 KiB after all batches.

## Reading the numbers

- **No failures** at 20 or 50 concurrent streams; every stream
  delivered all 6 chunks plus `[DONE]`.
- **Incremental passthrough holds under load**: once a stream
  starts, its chunks keep the upstream's ~0.9 s spread instead of
  arriving buffered in one burst.
- **Starts queue at ×50**: ×20 time-to-first-byte stayed
  0.009–0.038 s, but ×50 reached ~1.5 s, and the slowest total was
  ~2.4 s against a 0.9 s ideal. With 2 workers, concurrent requests
  wait for a worker before their stream begins; they are delayed, not
  dropped. Non-streaming shows the same queueing (50 requests, 2.59 s
  wall against a 0.05 s upstream delay).
- Memory stayed small (~5 MiB RSS) across 120 requests.

## Limitations

- Local stub upstream only; a real provider/9RouterX upstream adds
  its own latency, TLS, and rate limits, none of which this measures.
- One machine, loopback, small bodies; no soak test, no mid-stream
  upstream death, no slow-client backpressure test.
- Worker count is fixed at 2 in code; raising it is the obvious
  knob if start queueing matters, untested here.

Reproduce:

```sh
export PATH="$HOME/.blood/bin:$PATH"
blood build -o bloodrouter-bin
python3 tools/load_test.py ./bloodrouter-bin
```
