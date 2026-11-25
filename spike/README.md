# Spike

Scratch checks for the design in [../docs/design.md](../docs/design.md), section 10 (phase 0).

- `relate_checks.py`: what Relate 1.2.x does on Windows (vector, full-text, file store, threads, transactions, Cypher, scale). All pass as of 2026-11-24.
- `model_smoke.py`: speed and tool-calling reliability of local models through Ollama.

Run with `.venv\Scripts\python.exe -I spike\<script>.py`.

## Results so far (2026-11-24, Intel Core Ultra 7 355, 32 GB, CPU only, Ollama 0.40.18)

Relate: every check passes (see `relate_checks.py`). 20,000 chunks x 768 dimensions: insert 6.6 s, exact vector search about 47 ms.

Embeddings: `nomic-embed-text` gives 768 dimensions; 16 short texts in 3 s.

Chat models, 6 questions x 3 runs, 5 tools (`model_smoke.py`, 4096 context, temperature 0):

| Model | Right tool + argument | Generation | Time to a tool call (median) | Full round trip (question, tool, answer) |
|---|---|---|---|---|
| `qwen3:4b-instruct-2507-q4_K_M` | 18/18 | 12.3 tok/s | 3.9 s | 10.0 s |
| `qwen3:8b` (`think: false`) | 18/18 | 6.8 tok/s | 5.5 s | 15.4 s |
| `qwen3:4b` (the default tag) | 18/18 | 13.4 tok/s | 34.9 s | 94.3 s |

Finding: the default `qwen3:4b` tag is a **thinking-only** build. `think: false` is ignored and it spends 200 to 3,500 tokens reasoning (`latency_probe.py`); it is unusable here. Use the **instruct** build for 4B. The 8B honours `think: false`.

Caveat: 6 easy questions only. The real comparison needs the eval set (design section 7). `gpt-oss:20b` is not tested yet.

## Clean-up checklist (reminder)

When the model choice is made, **delete the models that lost**. They are large, and Ollama keeps them until removed.

```powershell
$o = "$env:LOCALAPPDATA\Programs\Ollama\ollama.exe"
& $o list            # what is installed, with sizes
& $o rm <model>      # remove one
```

Pulled for the spike: `nomic-embed-text`, `qwen3:4b`, `qwen3:8b` (about 8 GB together). Candidates not yet pulled: `gpt-oss:20b` (about 14 GB), `qwen3-embedding:0.6b`. Models live under `%USERPROFILE%\.ollama\models`.

Also remove when done, if wanted: the `.venv` (`spike` needs only `relate-db` and `httpx`), and Ollama itself (`winget uninstall Ollama.Ollama`).
