# Spike

Feasibility checks for Allay, kept as the record of how Relate and the local models were checked. The design they support is in [../docs/design.md](../docs/design.md).

- `relate_checks.py`: what Relate does on Windows (vector index and search, full-text, file store reopen, threads, transactions, Cypher features, scale). `scripts/check-relate` runs it.
- `model_smoke.py`: speed and tool-calling reliability of local models through Ollama. `scripts/check-models` runs it.
- `latency_probe.py`, `writer_probe.py`, `dialect_probe.py`, `inspect_graph.py`: smaller probes (model latency, writing to the store, Cypher dialect, looking at a store).

Run with `.venv\Scripts\python.exe -I spike\<script>.py`.

## Results (2026-11-24, Intel Core Ultra 7 355, 32 GB, CPU only, Ollama 0.40.18)

Relate: every check passes (see `relate_checks.py`). 20,000 chunks x 768 dimensions: insert 6.6 s, exact vector search about 47 ms.

Embeddings: `nomic-embed-text` gives 768 dimensions; 16 short texts in 3 s.

Chat models, 6 questions x 3 runs, 5 tools (`model_smoke.py`, 4096 context, temperature 0):

| Model | Right tool + argument | Generation | Time to a tool call (median) | Full round trip (question, tool, answer) |
|---|---|---|---|---|
| `qwen3:4b-instruct-2507-q4_K_M` | 18/18 | 12.3 tok/s | 3.9 s | 10.0 s |
| `qwen3:8b` (`think: false`) | 18/18 | 6.8 tok/s | 5.5 s | 15.4 s |
| `qwen3:4b` (the default tag) | 18/18 | 13.4 tok/s | 34.9 s | 94.3 s |

Finding: the default `qwen3:4b` tag is a **thinking-only** build. `think: false` is ignored and it spends 200 to 3,500 tokens reasoning (`latency_probe.py`); it is unusable here. Use the **instruct** build for 4B. The 8B honours `think: false`.

Caveat: 6 easy questions only. They show speed and basic tool choice, not answer quality; that is what the eval in `evals/` measures. `gpt-oss:20b` was not tested.

Ollama keeps every model it has pulled until it is removed (`ollama list`, `ollama rm <model>`); models live under `%USERPROFILE%\.ollama\models`.
