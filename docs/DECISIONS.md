# Decisions — bloodrouter consolidation port

Ringkasan keputusan dari `SYNC.md` bloodgate untuk bloodrouter setelah konsolidasi: **bloodrouter kanonis**, bloodgate menjadi referensi arsip. Port ini satu PR; setelah merge bloodgate dibanner/arsip di reposisinya.

## Arsitektur dan peran

- **bloodrouter kanonis** — gateway LLM Blood untuk awesome-blood-agents; bloodgate referensi arsip, tidak ada PR dobel awesome-blood-agents.
- Upstream hanya **plain HTTP localhost** (`http://127.0.0.1[:port][/path]` / `http://localhost[:port][/path]`), authority diparse, spoof/userinfo ditolak, enforced saat startup sebelum serve, error sebut upstream/variabel, exit 2.
- bloodrouter **tidak memegang provider API key**; keys stay di local router di belakang gateway; caller `Authorization` diteruskan upstream, streaming included.
- `/v1/models` dari konfigurasi; konfigurasi model kosong fallback `default` agar tidak pernah kosong, label `bloodrouter`.

## Fallback dan streaming

- Non-streaming fallback **hanya transport failure atau 502/503/504**, tidak pernah 4xx dan tidak pernah 500 (bisa sudah bill tokens).
- Streaming SSE incremental passthrough, satu upstream dipilih di awal, **no fallback mid-SSE**; piped SSE tidak bawa header `X-Bloodrouter-Upstream`, header hanya non-streaming.
- Body cap 1 MiB → `413` framework (route chat BodyPlan.Worker, audit 2 Jan 2027); model kosong → `400`; error lain bentuk OpenAI.
- Chat di worker pool (8), bukan inline reactor; akumulasi stream hanya tail 64 KiB per flight, dibebaskan saat selesai, cap stream 64 MiB.

## Proses

- **PR-first**: branch + PR, tidak push langsung main, merge hanya atas OK eksplisit Kang Willy kecuali bundle push+PR+merge sekaligus; commit kecil satu perubahan semantik; kabari link PR sisi lain.
- Parity/perubahan dicatat di dokumen ini/README pada PR yang sama; Blood 0.0.30 pinned, pre-alpha, rerun `blood check` + `blood test` sebelum klaim paritas.
- Hardening audit source 2 Jan 2027: duplicate JSON key ditolak 400 sebelum routing (parser differential std.json), auth+budget sebelum decode JSON, file budget AtomicFile 0600 durable, cap eksplisit (body 1 MiB, stream 64 MiB, tail 64 KiB, 8 worker, 64 in-flight, 64 koneksi), pin compiler manual + SHA dicatat, scrub env BLOOD_* saat build, supervisor + MemoryMax (contoh examples/bloodrouter.service).
