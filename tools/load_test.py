#!/usr/bin/env python3
"""Concurrency / SSE load test for bloodrouter (no provider keys).

Self-contained: starts two threaded local SSE upstreams (a distinct
implementation from the bundled single-threaded mock_upstream.py --
still a local stub, NOT a real provider or 9RouterX), launches the
bloodrouter binary against them, then fires concurrent streaming and
non-streaming chat requests through the gateway.

Usage: python3 tools/load_test.py [path-to-bloodrouter-bin]
Prints JSON results. Exit 1 if any request fails.
"""
import concurrent.futures as cf
import http.client
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CHUNKS = 6
CHUNK_DELAY = 0.15  # seconds between SSE chunks upstream


class Upstream(BaseHTTPRequestHandler):
    name = "?"

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        req = json.loads(self.rfile.read(n) or b"{}")
        if req.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            for i in range(CHUNKS):
                chunk = {"id": "chatcmpl-load", "object": "chat.completion.chunk",
                         "model": req.get("model"),
                         "choices": [{"index": 0, "delta": {"content": f"tok{i} "},
                                      "finish_reason": None}]}
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()
                time.sleep(CHUNK_DELAY)
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        time.sleep(0.05)
        out = {"id": "chatcmpl-load", "object": "chat.completion",
               "model": req.get("model"),
               "choices": [{"index": 0, "message": {"role": "assistant",
                            "content": f"hello from {self.name}"},
                            "finish_reason": "stop"}]}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def start_upstream(name, port):
    handler = type(f"Up{name}", (Upstream,), {"name": name})
    srv = ThreadingHTTPServer(("127.0.0.1", port), handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def one_stream(port, idx):
    t0 = time.monotonic()
    first = last = None
    events = 0
    done = False
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    body = json.dumps({"model": "a/load", "stream": True,
                       "messages": [{"role": "user", "content": "hi"}]})
    conn.request("POST", "/v1/chat/completions", body,
                 {"Content-Type": "application/json"})
    resp = conn.getresponse()
    if resp.status != 200:
        return {"ok": False, "status": resp.status, "idx": idx}
    buf = b""
    while True:
        data = resp.read1(4096)
        if not data:
            break
        now = time.monotonic()
        if first is None:
            first = now
        last = now
        buf += data
        while b"\n\n" in buf:
            event, buf = buf.split(b"\n\n", 1)
            if event.strip().startswith(b"data:"):
                events += 1
                if b"[DONE]" in event:
                    done = True
    conn.close()
    return {"ok": done and events == CHUNKS + 1, "events": events, "done": done,
            "ttfb_s": round(first - t0, 3) if first else None,
            "spread_s": round(last - first, 3) if first and last else None,
            "total_s": round(time.monotonic() - t0, 3)}


def one_plain(port, idx):
    t0 = time.monotonic()
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=60)
    body = json.dumps({"model": "a/load",
                       "messages": [{"role": "user", "content": "hi"}]})
    conn.request("POST", "/v1/chat/completions", body,
                 {"Content-Type": "application/json"})
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    ok = resp.status == 200 and b"hello from A" in data
    return {"ok": ok, "status": resp.status,
            "upstream": resp.getheader("X-Bloodrouter-Upstream"),
            "total_s": round(time.monotonic() - t0, 3)}


def run_batch(label, fn, port, count):
    t0 = time.monotonic()
    with cf.ThreadPoolExecutor(max_workers=count) as ex:
        results = list(ex.map(lambda i: fn(port, i), range(count)))
    wall = time.monotonic() - t0
    ok = sum(1 for r in results if r["ok"])
    out = {"label": label, "count": count, "ok": ok, "failed": count - ok,
           "wall_s": round(wall, 2)}
    spreads = [r["spread_s"] for r in results if r.get("spread_s") is not None]
    if spreads:
        out["chunk_spread_s"] = {"min": min(spreads), "max": max(spreads)}
    ttfbs = [r["ttfb_s"] for r in results if r.get("ttfb_s") is not None]
    if ttfbs:
        out["ttfb_s"] = {"min": min(ttfbs), "max": max(ttfbs)}
    totals = [r["total_s"] for r in results]
    out["total_s"] = {"min": min(totals), "max": max(totals)}
    fails = [r for r in results if not r["ok"]][:3]
    if fails:
        out["sample_failures"] = fails
    return out


def rss_kb(pid):
    try:
        for line in open(f"/proc/{pid}/status"):
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    except OSError:
        pass
    return None


def main():
    binary = sys.argv[1] if len(sys.argv) > 1 else "./bloodrouter-bin"
    gw_port, a_port, b_port = 19200, 19201, 19202
    start_upstream("A", a_port)
    start_upstream("B", b_port)
    config = json.dumps({
        "upstreams": [
            {"name": "A", "base": f"http://127.0.0.1:{a_port}", "models": ["a/load"]},
            {"name": "B", "base": f"http://127.0.0.1:{b_port}", "models": ["b/load"]},
        ],
        "keys": [],
        "models": ["a/load", "b/load"],
    })
    env = dict(os.environ, BLOODROUTER_PORT=str(gw_port),
               BLOODROUTER_BUDGET_FILE="/tmp/bloodrouter-load-budget.json",
               BLOODROUTER_CONFIG=config)
    proc = subprocess.Popen([binary], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        for _ in range(100):
            try:
                c = http.client.HTTPConnection("127.0.0.1", gw_port, timeout=2)
                c.request("GET", "/health")
                if c.getresponse().status == 200:
                    break
            except OSError:
                time.sleep(0.1)
        else:
            print(json.dumps({"ok": False, "error": "gateway did not start"}))
            return 1
        rss0 = rss_kb(proc.pid)
        results = [
            run_batch("stream x20", one_stream, gw_port, 20),
            run_batch("stream x50", one_stream, gw_port, 50),
            run_batch("non-stream x50", one_plain, gw_port, 50),
        ]
        rss1 = rss_kb(proc.pid)
        print(json.dumps({"ok": all(r["failed"] == 0 for r in results),
                          "upstream": "threaded python SSE stub (not a provider)",
                          "chunks_per_stream": CHUNKS,
                          "chunk_delay_s": CHUNK_DELAY,
                          "gateway_rss_kb": {"before": rss0, "after": rss1},
                          "results": results}, indent=2))
        return 0 if all(r["failed"] == 0 for r in results) else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    sys.exit(main())
