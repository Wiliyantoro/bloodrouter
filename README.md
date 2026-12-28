# bloodrouter
LLM gateway/router in Blood: fallback across OpenAI-compatible chat completions upstreams.

Usage:
- `blood build` then `./bloodrouter "your prompt"`.
- Upstreams: comma list in `BLOODROUTER_UPSTREAMS` (each base URL ending in `/v1`), default two local Ollama endpoints.
- Bearer: `BLOODROUTER_BEARER` sent as `Authorization: Bearer <token>`.
- On 5xx/4xx/connection failure the router tries the next upstream; the first 2xx reply with a `choices[0].message.content` is printed.

