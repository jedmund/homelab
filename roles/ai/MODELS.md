# Models

Reference for the GGUFs installed on `max` under `/mnt/storage/models/ai/`
([model storage](../model_storage/README.md)) and served by `llama-swap` (chat / reranking / decisions) and TEI (embeddings). The `ai_models`
list in `roles/ai/defaults/main.yml` references each file by name; keep this
document and that list in sync when adding or removing a model.

Hardware budget after the 2026-06-01 rebuild: 3x NVIDIA RTX Pro 6000
Blackwell, 288 GB VRAM total. Two are Max-Q Workstation Edition (300 W,
indices 0 and 1); one is full Workstation Edition (600 W, index 2). All
three are bandwidth-comparable enough that llama.cpp's default layer-split
works in shared mode without an explicit `--tensor-split`; if profiling
shows the 600 W card under-utilised, tune via `--tensor-split 1,1,1.1`.
Sizes below are rough on-disk numbers for the quant chosen; live VRAM is
usually a bit higher once KV cache is allocated.

## GPU allocation modes

llama-swap and SGLang share the same three cards via a deploy-time toggle.
The `ai_gpu_mode` variable in `roles/ai/defaults/main.yml` controls the
split:

| Mode | llama-swap GPUs | SGLang GPUs | When to pick |
|---|---|---|---|
| `split` (default) | index 2 (96 GB) | indices 0,1 via TP=2 (192 GB) | Concurrent vLLM (GLM 5.3 Flash Spark by default) + llama-swap. Smaller llama-swap catalogue (no gpt-oss). |
| `shared` | indices 0,1,2 (288 GB) | none (SGLang torn down) | Heavy llama-swap workloads needing the big models; the dedicated vLLM container is off. |

Switch via `make deploy-ai-split` or `make deploy-ai-shared`. Switching
restarts the llama-swap container (drops resident models; next request
pays the cold-load tax) and, in shared mode, runs `docker compose -p
sglang down` so the Max-Q pair isn't contended. SGLang model load on
V4 Flash is several minutes either way, so treat the toggle as a
deliberate mode change, not a hot swap.

## llama-swap usage modes (within a given GPU mode)

The catalog is organised around three usage modes via the `chat`, `code`,
and `code-heavy` llama-swap groups. In `ai_gpu_mode: shared` all three
modes are available; in `split` mode only the chat group is loadable
(the `code` and `code-heavy` entries are filtered out of the rendered
`llama-swap.yaml` via their `requires_mode: shared` flag).

| Usage mode | Active | Group occupancy | VRAM live | Available in |
|---|---|---|---|---|
| 1: solo coding | `gpt-oss` | `code-heavy` (exclusive: true) | ~125 GB | shared |
| 2: coexistence | a `code` model (none installed) + a chat model | `code` + `chat` | ~135 GB + ~36-54 GB | shared |
| 3: chat alone | any chat model | `chat` only | ~36-75 GB | split + shared |

In split mode, only mode 3 is reachable (single 96 GB card). The
Qwen3.8 entries are sized for coexistence with the code group in shared
mode:

- `qwen3.8` (dense Q6 MTP) at `-c 131072 --parallel 2` -> under ~36 GB
  live (hybrid attention, so cheaper KV; not yet measured). The
  `qwen3.8-q8` variant adds ~6 GB of weights on top.
- `qwen3.8-humanlike` (dense Q8_0, no MTP) at `-c 131072 --parallel 2`
  -> ~32 GB live on a single card (measured 2026-10-02).

The other chat-tier entries (`gemma4`, `gemma4-uncensored`,
`gemma-e4b-uncensored`) keep their
larger contexts because they're picked manually; in shared mode loading
one while a code-group model is resident may OOM (unload the code slot first).
In split mode the chat group has the WS card to itself, so all of them
fit individually. The separate `decision` group makes OpenJev available in
both GPU modes. It can coexist with chat, but its weights, vision projector,
and context also consume VRAM; check combined usage before loading a larger
chat model. Exclusive `code-heavy` requests may evict OpenJev.

## Installed models

### qwen3.8: daily driver

Two entries off the same repo, one per quant tier. Both live in the
`chat` group (`swap: true`), so only one is resident at a time and the
second costs disk only.

| llama-swap entry | Quant | File | ~Disk |
|---|---|---|---|
| `qwen3.8` (alias `qwen3.8:27b`) | UD-Q6_K_XL | `Qwen3.8-27B-UD-Q6_K_XL.gguf` | ~26 GB |
| `qwen3.8-q8` (alias `qwen3.8:27b-q8`) | UD-Q8_K_XL | `Qwen3.8-27B-UD-Q8_K_XL.gguf` | ~32 GB |

- **Files**: weights at the top level per the table above; mmproj at
  `Qwen3.8-27B/mmproj-F16.gguf` (per-model subdir, shared by both
  entries).
- **Source**: `unsloth/Qwen3.8-27B-GGUF`
- **Pull**:
  - `hf download unsloth/Qwen3.8-27B-GGUF --include "*UD-Q6_K_XL*.gguf" --local-dir .`
  - `hf download unsloth/Qwen3.8-27B-GGUF --include "*UD-Q8_K_XL*.gguf" --local-dir .`
  - `hf download unsloth/Qwen3.8-27B-GGUF --include "mmproj-F16.gguf" --local-dir ./Qwen3.8-27B/`
- **Why**: Dense 27B, multimodal, 256K native context (1M with YaRN,
  not configured here). Replaced the Qwen3.6 entries on 2026-10-04 and
  is the default for opencode and pi-agents. Q6 is the everyday tier
  because dense decode reads all weights, so bigger quants cost real
  throughput; Q8 is there to be picked by name when quality matters
  more than tok/s, and should run near half the Q6 decode speed, with
  MTP clawing some of that back on accepted drafts.
- **VRAM**: live footprint not yet measured. The `-c 131072 --parallel 2`
  sizing (two sticky 64K slots, q8_0 KV) should land under ~36 GB
  live for the Q6 entry, because the Qwen3.5-lineage
  hybrid layout (three Gated DeltaNet blocks per full-attention block)
  means only a quarter of the layers carry a growing KV cache. Q8 adds
  ~6 GB of weights on top. Widen `-c` once the real numbers are known.
- **Notes**: MTP is built into the base GGUF, so both entries run
  `--spec-type draft-mtp --spec-draft-n-max 6`, which needs llama.cpp
  from 2026-05-16 or newer. GGUF architecture
  is `qwen35`; an unknown-architecture or unknown-flag error in
  `docker logs llama-swap` means the bundled llama.cpp is stale, and
  `docker pull ghcr.io/mostlygeek/llama-swap:cuda` on `max` fixes it.
  Sampling uses Qwen's thinking-mode values; for instruct-style use
  Qwen recommends `--temp 0.7 --top-p 0.80` with a presence penalty
  instead. `--mmproj` wires up vision.

### qwen3.8-humanlike: casual-voice finetune

- **Files**: `Qwen3.8-27B-Humanlike-Chat-Q8_0.gguf` (top-level, ~29 GB)
- **Source**: `LessThanThreeAI/Qwen3.8-27B-Humanlike-Chat-GGUF`
- **Pull**: `hf download LessThanThreeAI/Qwen3.8-27B-Humanlike-Chat-GGUF Qwen3.8-27B-Humanlike-Chat-Q8_0.gguf --local-dir .`
- **Why**: Finetune of `huihui-ai/Huihui-Qwen3.8-27B-abliterated` that
  replies in a short, casual texting voice without a system prompt, and
  switches to full answers or tool calls when asked. The base is
  abliterated, so it refuses little.
- **VRAM**: ~32 GB live on GPU 2 at `-c 131072 --parallel 2` (measured
  2026-10-02 with no requests in flight); Q8_0 weights are ~29 GB.
- **Notes**: The GGUF is text only and has no MTP head, so the entry has
  no `--mmproj` and no `--spec-type draft-mtp`. Sampling follows the
  model card (`--temp 1.0 --top-p 0.95 --top-k 20`). Thinking is on by
  default with `--jinja`; send
  `chat_template_kwargs: {"enable_thinking": false}` for direct replies.
  Upstream checksums are in the repo's `SHA256SUMS`.

### qwen4-flash: Qwen4 MoE, on trial

- **Files** (all under `Qwen4-35B-A3B/`, ~63 GB):
  - Weights: `UD-Q8_K_XL/Qwen4-35B-A3B-UD-Q8_K_XL-00001-of-00002.gguf`
    (~40.5 GB)
  - N-gram table: `UD-Q8_K_XL/Qwen4-35B-A3B-UD-Q8_K_XL-00002-of-00002.gguf`
    (~21.8 GB, Q8_0)
  - mmproj: `mmproj-F16.gguf` (~0.9 GB)
- **Source**: `unsloth/Qwen4-35B-A3B-GGUF`
- **Pull** (from `/mnt/storage/models/ai/`):
  - `hf download unsloth/Qwen4-35B-A3B-GGUF --include "UD-Q8_K_XL/*" --include "mmproj-F16.gguf" --local-dir ./Qwen4-35B-A3B/`
  - Give each pattern its own `--include`. With `hf` 2.4, a second value
    after one `--include` is read as an explicit filename, and the
    pattern is then ignored.
- **Why**: Qwen4 MoE (35B total, 3B active, plus a 20B-value n-gram
  embedding table), multimodal, 1M native context. Q8_K_XL because MoE
  decode reads only the active experts, so the larger quant is close to
  free in throughput. Added alongside `qwen3.8` for comparison; it is not
  a consumer default.
- **VRAM**: live footprint not yet measured. `-ot per_layer_token_embd=CPU`
  keeps the ~22 GB n-gram table in system RAM, so roughly 40 GB of
  weights plus KV go to the GPU. Qwen4 alternates three Gated DeltaNet
  blocks with one sparse-attention block, so only 10 of 40 layers keep a
  KV cache (2 KV heads x 256 dims plus a 128-dim indexer key, roughly
  12 KB per token at q8_0). `-c 2097152 --parallel 2` gives two slots at
  the full 1M native context, estimated at ~24 GB of KV on top of the
  weights, ~65-70 GB on the 96 GB split-mode card. Confirm with
  `nvidia-smi` on first load.
- **Notes**: The MTP head is in every quant (the repo's separate `MTP/`
  file is not needed). The entry runs `--spec-type draft-mtp
  --spec-draft-n-max 2`, Unsloth's recommended depth. If replies come
  back garbled, remove the `--spec-*` flags first. Needs llama.cpp
  b12969 or newer (ggml-org/llama.cpp#33626). Older builds that know the
  `qwen4exp` architecture still fail at load with `unknown pre-tokenizer
  type: 'qwen4'`; build 12949 (the `llama-swap:cuda` image of 2026-12-03)
  is one of them. Check with `docker exec llama-swap /app/llama-server
  --version` and pull a newer image if the build is below 12969. Smaller or larger n-gram tables from the repo's `engram/`
  folder can be swapped in with `--ple`; see the upstream
  `engram/README.md`. Sampling uses the model card's thinking-mode
  values. Thinking effort is `high` by default; send
  `chat_template_kwargs: {"enable_thinking": false}` for direct replies.

### gemma4: different lineage from Qwen

- **Files**:
  - Weights: `gemma-4-31B-it-UD-Q6_K_XL.gguf` (top-level)
  - mmproj: `gemma-4-31B-it/mmproj-F16.gguf` (per-model subdir)
- **Source**: `unsloth/gemma-4-31B-it-GGUF`
- **Pull**:
  - `hf download unsloth/gemma-4-31B-it-GGUF --include "*UD-Q6_K_XL*.gguf" --local-dir .`
  - `hf download unsloth/gemma-4-31B-it-GGUF --include "mmproj*.gguf" --local-dir ./gemma-4-31B-it/`
- **Why**: Google's top-of-Arena open dense model. Multimodal (text +
  image), 256K context. Kept around to have a non-Qwen-family option
  when comparing answers or hitting Qwen-specific quirks. Bumped to
  Q6_K_XL once the second Blackwell arrived; same
  reasoning (dense throughput cost is real, Q6 is the sweet spot).
- **VRAM**: ~25 GB on disk; ~55 GB live with `--parallel 4 -c 262144`
  (four sticky 64K slots, q8_0 KV).
- **Notes**: Sampling uses Google's recommended values (`--top-k 64`).
  No MTP variant available upstream. `--mmproj` wires up vision;
  Gemma 4's image input format follows the standard llama-server
  vision protocol.

### gemma4-uncensored: abliterated MoE Gemma 4

- **Files**:
  - Weights: `Gemma4-26B-A4B-Uncensored-HauhauCS-Balanced-Q8_K_P.gguf`
  - mmproj: `mmproj-Gemma4-26B-A4B-Uncensored-HauhauCS-Balanced-f16.gguf` (verify after download)
- **Source**: `HauhauCS/Gemma4-26B-A4B-Uncensored-HauhauCS-Balanced`
- **Pull**:
  - `hf download HauhauCS/Gemma4-26B-A4B-Uncensored-HauhauCS-Balanced Gemma4-26B-A4B-Uncensored-HauhauCS-Balanced-Q8_K_P.gguf --local-dir .`
  - `hf download HauhauCS/Gemma4-26B-A4B-Uncensored-HauhauCS-Balanced mmproj-Gemma4-26B-A4B-Uncensored-HauhauCS-Balanced-f16.gguf --local-dir .`
- **Why**: Abliterated MoE companion to the dense `gemma4` entry. 26B
  total / 4B active per token, so decode speed is closer to a 4B model
  than to the 31B dense flagship. "Balanced" abliteration removes
  refusals less aggressively than "Aggressive", which keeps benign-task
  coherence higher; the tradeoff is a few more residual refusals.
- **VRAM**: ~33 GB on disk; ~60 GB live with `--parallel 4 -c 262144`
  (four sticky 64K slots, q8_0 KV).
- **Notes**: Q8_K_P (~10 bpw) is HauhauCS's analog of Unsloth's
  UD-Q8_K_XL. MoE means the bigger quant is essentially free in tok/s.
  Sampling uses Gemma's recommended `--top-k 64`. `--mmproj` wires up
  vision; image inputs require the mmproj file to be present alongside
  the weights before llama-server boots.

### gemma-e4b-uncensored: small dense Gemma 4 (abliterated)

- **Files**:
  - Weights: `Gemma-4-E4B-Uncensored-HauhauCS-Aggressive-Q8_K_P.gguf`
  - mmproj: `mmproj-Gemma-4-E4B-Uncensored-HauhauCS-Aggressive-f16.gguf` (verify after download)
- **Source**: `HauhauCS/Gemma-4-E4B-Uncensored-HauhauCS-Aggressive`
- **Pull**:
  - `hf download HauhauCS/Gemma-4-E4B-Uncensored-HauhauCS-Aggressive Gemma-4-E4B-Uncensored-HauhauCS-Aggressive-Q8_K_P.gguf --local-dir .`
  - `hf download HauhauCS/Gemma-4-E4B-Uncensored-HauhauCS-Aggressive mmproj-Gemma-4-E4B-Uncensored-HauhauCS-Aggressive-f16.gguf --local-dir .`
- **Why**: Small dense Gemma 4 "E4B" variant for quick low-latency
  tasks; abliterated for cases where refusal training on a small model
  gets noisy. Sized similarly to `qwen3-small` but kept in the GPU
  `chat` group rather than the CPU `cpu` group because it's intended
  for interactive use, not compaction.
- **VRAM**: ~5 GB on disk; ~12 GB live with `--parallel 4 -c 131072`
  (four sticky 32K slots, q8_0 KV). Lower context budget than the
  rest of the chat group because a 4B model isn't typically reached
  for project-scale conversations.
- **Notes**: "Aggressive" abliteration removes refusal vectors more
  thoroughly; possible coherence leak on benign prompts. Swap for a
  Balanced HauhauCS build if that bites in practice. `--mmproj` wires
  up vision; image inputs require the mmproj file alongside the
  weights before llama-server boots.

### gpt-oss-20b: compact native-MXFP4 MoE

- **File**: `gpt-oss-20b-mxfp4.gguf`
- **Source**: HuggingHack's local snapshot of `openai/gpt-oss-20b` at
  `/mnt/files/HuggingHack/openai/gpt-oss-20b`. The snapshot is already
  natively MXFP4-quantized; convert it to GGUF without an additional weight
  quantization step:
  `python3 convert_hf_to_gguf.py /mnt/files/HuggingHack/openai/gpt-oss-20b --outfile /mnt/storage/models/ai/gpt-oss-20b-mxfp4.gguf --outtype auto`
- **Why**: OpenAI's open-weight 20B MoE (~3.6B active per token) gives a
  lower-latency GPT-OSS option than the 120B entry while fitting easily on
  the single GPU used by split mode. It is in the `chat` group and is
  available in both GPU allocation modes.
- **VRAM**: ~13.8 GB on disk; the native MXFP4 model needs roughly 18 GB at
  131K context with four parallel slots, leaving substantial headroom on
  `max`.
- **Notes**: Uses the embedded Harmony chat template via `--jinja`. Keep
  sampling at temperature 1.0 and top-p 1.0, and do not apply a repetition
  penalty.

### gpt-oss: different-lineage check against Qwen/Gemma

- **File**: `UD-Q6_K_XL/gpt-oss-120b-UD-Q6_K_XL-00001-of-00002.gguf`
  (organised under a per-quant subdirectory; verify the actual shard
  count after download and adjust the path if it differs).
- **Source**: `unsloth/gpt-oss-120b-GGUF`
- **Pull**: `hf download unsloth/gpt-oss-120b-GGUF --include "*UD-Q6_K_XL*.gguf" --local-dir ./UD-Q6_K_XL/`
- **Why**: OpenAI's open-weight 120B MoE (~5.1B active per token). The
  heavy reasoning option, and a cross-family comparison against
  Qwen/Gemma on hard problems. Lives in the `code-heavy` group
  (`exclusive: true`), so loading it evicts the chat group; pick it
  when you want max quality and accept that chat models will need to
  reload on the next request.
- **VRAM**: ~95 GB on disk; ~125 GB live with `--parallel 4 -c 131072`
  (four sticky 32K slots, q8_0 KV). That leaves room to grow the
  context if a heavier session warrants it.
- **Notes**: Split GGUF. `--jinja` for the chat template. Four
  parallel slots so cross-lineage comparison benefits from prefix-cache stickiness across project conversations.

### bge-reranker: RAG reranker

- **File**: `bge-reranker-v2-m3-Q8_0.gguf`
- **Source**: `gpustack/bge-reranker-v2-m3-GGUF`
- **Pull**: `hf download gpustack/bge-reranker-v2-m3-GGUF --include "*Q8_0*.gguf" --local-dir .`
- **Why**: Reranks retrieval hits for OpenWebUI's RAG. Low volume, so it stays
  in llama-swap rather than getting its own container.
- **VRAM**: ~600 MB. Short TTL (300s) so it unloads quickly between bursts.

### openjev: text and vision decisions

- **Files**: `OpenJev/OpenJev-Q8_0.gguf` (28.6 GB) and
  `OpenJev/mmproj-OpenJev-BF16.gguf` (931 MB).
- **Source**: [ggml-org/OpenJev-GGUF](https://huggingface.co/ggml-org/OpenJev-GGUF),
  converted from [openjev/openjev](https://huggingface.co/openjev/openjev).
  Use this conversion with its matching vision projector; the original
  author's separate `openjev/openjev-GGUF` release is text-only.
- **Pull on `max`** before deploying the catalogue change:

  ```sh
  hf download ggml-org/OpenJev-GGUF \
    OpenJev-Q8_0.gguf mmproj-OpenJev-BF16.gguf \
    --local-dir /mnt/storage/models/ai/OpenJev
  ```

- **Runtime**: Native `/v1/systemone` support was merged into llama.cpp on
  [2026-10-02](https://github.com/ggml-org/llama.cpp/pull/29818), including
  OpenJev vision. The inspected `max` runtime on 2026-10-30 was llama-swap
  v267 (`5fd9b70`) with llama.cpp build 11889 (`d854d98ba`); both support
  this endpoint. This checkpoint does not need the AutoTrust JEV patch.
- **Serving**: Select `openjev` (alias `openjev:27b-q8`). One 16,384-token
  slot, GPU offload, and the BF16 projector are configured in both GPU
  allocation modes. The `decision` group is non-exclusive and has a
  five-minute idle TTL. Live VRAM and inference quality remain unmeasured
  on `max`; the 29.5 GB download size is not a live VRAM estimate.
- **License**: Weights are CC BY-NC 4.0, with attribution required. The
  [author's model card](https://huggingface.co/openjev/openjev#licence)
  describes the separate commercial licensing option.

After an authorized deployment, confirm `openjev` appears in
`http://192.168.1.100:11434/v1/models`, then exercise the decision endpoint
from a permitted LAN client. It returns typed answers, not chat text:

```sh
curl --fail-with-body http://192.168.1.100:11434/v1/systemone \
  -H 'Content-Type: application/json' \
  -d '{"model":"openjev","state":"Please refund the duplicate charge.",
       "questions":{"refund":{"type":"noul",
       "instructions":"Does the customer request a refund?"}}}'
```

For vision, this probe sends a local PNG as a data URL and asks a yes/no
question. Replace `/path/to/screenshot.png` with an image whose contents
you can verify. Keep requests to one image and at most 52 choice options;
these are the original model's documented per-request and single-pass
limits. The full prompt, including image tokens, must fit the configured
context.

```sh
python3 - /path/to/screenshot.png <<'PY' | \
  curl --fail-with-body http://192.168.1.100:11434/v1/systemone \
    -H 'Content-Type: application/json' --data-binary @-
import base64
import json
from pathlib import Path
import sys

image = base64.b64encode(Path(sys.argv[1]).read_bytes()).decode('ascii')
print(json.dumps({
    'model': 'openjev',
    'state': 'Inspect the supplied screenshot.',
    'images': ['data:image/png;base64,' + image],
    'questions': {'has_error': {
        'type': 'noul',
        'instructions': 'Does the screenshot show an error message?',
    }},
}))
PY
```

Verify that `answers.has_error.noul` is a number between 0 and 1 and check
it against the image. Repeat with a contrasting image. Confirm chat still
works with OpenJev loaded, and check GPU usage and unloading after five
idle minutes. A successful response verifies serving, not calibration on
Kizuna's tasks.

### embedding models (swap group): for project experimentation

Three GGUF embedding models served via llama-swap under the `embed` group
(`swap: true, exclusive: false`). Only one is resident at a time, but the
group coexists with `chat`, so RAG-style flows that need an embed model plus
a chat model in parallel work without contention. Use these for
domain/quality comparisons in project code; OpenWebUI's always-on RAG
embedding is on TEI (see Embeddings section below).

| llama-swap name | File | Source | ~Disk | ~VRAM live | Pooling |
|---|---|---|---|---|---|
| `bge-m3` | `bge-m3-Q8_0.gguf` | `gpustack/bge-m3-GGUF` | ~600 MB | ~1 GB | `cls` (encoder) |
| `qwen3-embed-0_6b` | `Qwen3-Embedding-0.6B-Q8_0.gguf` | `Qwen/Qwen3-Embedding-0.6B-GGUF` | ~700 MB | ~1.5 GB | `last` (decoder) |
| `qwen3-embed-4b` | `Qwen3-Embedding-4B-Q8_0.gguf` | `Qwen/Qwen3-Embedding-4B-GGUF` | ~4.5 GB | ~6 GB | `last` (decoder) |
| `qwen3-embed-8b` | `Qwen3-Embedding-8B-Q8_0.gguf` | `Qwen/Qwen3-Embedding-8B-GGUF` | ~7.5 GB | ~8 GB | `last` (decoder) |

- **Pull**:
  - `hf download gpustack/bge-m3-GGUF --include "*Q8_0*.gguf" --local-dir .`
  - `hf download Qwen/Qwen3-Embedding-0.6B-GGUF --include "*Q8_0*.gguf" --local-dir .`
  - `hf download Qwen/Qwen3-Embedding-4B-GGUF --include "*Q8_0*.gguf" --local-dir .`
  - `hf download Qwen/Qwen3-Embedding-8B-GGUF --include "*Q8_0*.gguf" --local-dir .`
    Note the `--include` filter: without it this repo pulls all six quants
    (~42 GB) rather than the one you want.
  - Verify filenames after download; the publishers occasionally tweak case
    or naming (e.g. `f16` vs `F16`, `Q8_0` vs `q8_0`). The `ai_models`
    entries assume the canonical names in the table above.
- **Why**: For embedding benchmark / domain-fit comparisons in project code.
  All three are OpenAI-compatible at `http://max:11434/v1/embeddings` with
  the `model` field set to the llama-swap name or alias.
- **Pooling gotcha**: BGE is encoder-style (`--pooling cls`); Qwen3-Embedding
  is decoder-style (`--pooling last`). Wrong pooling silently returns junk
  vectors with no error. The `args` in `ai_models` are already set
  correctly per model; don't crosswire them.
- **TTL**: 300s per entry: embedding workloads tend to be bursty so the
  short TTL releases VRAM quickly between sessions.

### unlimited-ocr: on-demand PDF page OCR

- **Files**:
  - Weights: `Unlimited-OCR/Unlimited-OCR-BF16.gguf`
  - mmproj: `Unlimited-OCR/mmproj-Unlimited-OCR-F16.gguf`
- **Source**: `sahilchachra/Unlimited-OCR-GGUF`, a llama.cpp conversion of
  `baidu/Unlimited-OCR` (the upstream repository publishes Transformers
  weights, not GGUF).
- **Pull**:
  `hf download sahilchachra/Unlimited-OCR-GGUF Unlimited-OCR-BF16.gguf mmproj-Unlimited-OCR-F16.gguf --local-dir ./Unlimited-OCR/`
- **Why**: Kizuna renders only PDF pages without a usable text layer and
  submits those page images to the OpenAI-compatible llama.cpp endpoint.
  Local Tesseract remains the availability fallback.
- **Runtime**: `ocr` is a non-exclusive swap group with a 300-second TTL.
  The model therefore coexists with chat/embedding work and releases VRAM
  shortly after an ingestion burst.

### qwen3-small: CPU-resident compaction model

- **File**: `Qwen3-4B-Instruct-2507-Q4_K_M.gguf`
- **Source**: `unsloth/Qwen3-4B-Instruct-2507-GGUF`
- **Pull**: `hf download unsloth/Qwen3-4B-Instruct-2507-GGUF --include "*Q4_K_M*.gguf" --local-dir .`
- **Why**: Used as opencode's `small_model` for context compaction. Lives
  on CPU (`-ngl 0`) for two reasons: (a) the larger quants fill most of
  the 192 GB VRAM budget once their KV pool is allocated, so a coresident
  GPU model would be tight; (b) compaction needs `persistent: true` to
  avoid a cold-load tax, but the `chat` group is `swap: true` and would
  evict it whenever a chat model swaps in. CPU placement sidesteps both,
  and the `cpu` group keeps the llama-server process warm so compaction
  skips the model-load tax on top of slow CPU prompt processing.
- **RAM**: ~2.5 GB resident; CPU-only via `-ngl 0`, with
  `--threads 12 --threads-batch 12`. On the earlier 9955WX it processed
  prompts at ~200 tok/s on long inputs, so a 100k-token compaction landed in
  the 5-8 minute range. It has not been re-measured on the 9985WX.
- **Notes**: Not for interactive chat: its `name`/`alias` is intentionally
  not exposed in OpenWebUI's normal model list (no one would pick it). The
  alias `qwen3:4b` exists so opencode can reach it under a friendly name.
  If compaction latency turns out to be too painful, the next escalation is
  the 1.5B variant of this family (~3-4 min on the same hardware).

## Speech-to-text (whisper / speaches, not llama-swap)

Voice input is served by the `whisper` container (speaches), not llama-swap.
The model lives in the `whisper-cache` named volume. Unlike TEI, speaches
does **not** lazy-download on first transcription: without a pre-pull,
the first request 404s with "Model '...' is not installed locally" and
OpenWebUI shows "Server Connection Error". The `Pre-pull whisper default
model` task in `tasks/main.yml` handles this idempotently on every deploy
(it skips the POST if the model is already in the cache).

- **Current model**: `Systran/faster-distil-whisper-large-v3` (pinned in
  `whisper_default_model` in `defaults/main.yml`). Distil variant is ~6x
  faster than `large-v3` for ~1% WER loss; good default for composer voice
  input. Switch to `Systran/faster-whisper-large-v3` for max accuracy on
  long-form transcription.
- **Manual pull** (if needed, e.g. after wiping the volume or adding a
  second model): `curl -X POST http://192.168.1.100:9000/v1/models/<id>`
  where `<id>` is a path from `GET /v1/registry?task=automatic-speech-recognition`.

## Embeddings (always-on, TEI)

Two TEI containers, each pinned to one model. TEI is single-model-per-container
by design, so each "always-on" embedding model adds one container. For
swap-loaded embedding models used in project experimentation, see the
"embedding models (swap group)" section above; those go through llama-swap
on `:11434`.

### tei: OpenWebUI RAG embedding (always-on)

- **Current model**: `Qwen/Qwen3-Embedding-0.6B` (1024-dim, multilingual,
  top-of-MTEB at this size). Read directly from local disk at
  `/opt/docker/ai/models/Qwen3-Embedding-0.6B/` (bind-mounted into the
  container at `/models/Qwen3-Embedding-0.6B`); no HF Hub pull at runtime.
- **History**: Was `nomic-ai/nomic-embed-text-v1.5` until 2026-05-24. Switched
  to consolidate around the Qwen3 family already used elsewhere in the stack,
  get a quality / multilingual bump, and drop the
  `tei_model_revision: e5cf08aa...` pin (which existed only to dodge a TEI
  serde-alias bug in newer nomic config revisions).
- **Endpoint**: `http://192.168.1.100:11435/v1/embeddings`. Consumed by
  OpenWebUI via `open_webui_rag_embedding_base_url` in
  `roles/open_webui/defaults/main.yml`.
- **Re-embed on switch**: collections embedded under one model can't be
  searched with another. Reset OpenWebUI vector storage (Admin -> Documents)
  and re-ingest after the migration.
- **Swap candidates**: `nomic-ai/nomic-embed-text-v2-moe` (multilingual MoE,
  smaller idle footprint), `Snowflake/snowflake-arctic-embed-l-v2.0`
  (multilingual, 1024-dim), or `Qwen/Qwen3-Embedding-4B` for max quality at
  ~7.6 GB resident.

### tei-jina: jina-embeddings-v5-text-small (deployed, not running)

- **Current model**: `jinaai/jina-embeddings-v5-text-small-retrieval`
  (1024-dim, 119+ languages, 32K context). Read from local disk at
  `/opt/docker/ai/models/jina-embeddings-v5-text-small-retrieval/`.
- **Status**: gated behind a compose profile and **not started**. Set
  `tei_jina_enabled: true` and re-run `deploy/ai.yml` to bring it up.
- **Endpoint when enabled**: `http://192.168.1.100:11436/v1/embeddings`.
- **Why it scores well for its size**: v5-small is built on
  `Qwen/Qwen3-0.6B-Base` and distilled from `Qwen3-Embedding-4B`, reaching
  67.7 MMTEB at 677M params, above `qwen3-embed-0_6b` and at 1024 dims
  rather than the 4B's 2560.
- **Pooling is passed explicitly** (`--pooling last`). TEI would normally
  read it from the sentence-transformers config, but upstream's
  `modules.json` references a `2_Normalize` module it does not ship, so TEI
  logs "Could not find a Sentence Transformers config" and falls back to its
  default. Wrong pooling returns junk vectors with no error.
- **Prompt prefixes**: `config_sentence_transformers.json` defines
  `query: "Query: "` and `document: "Document: "`. TEI does not apply these,
  so a consumer wanting the model's intended asymmetric retrieval behaviour
  must prepend them itself.
- **One task per container**: TEI serves a single merged-adapter variant.
  `retrieval` is downloaded; `text-matching`, `classification`, and
  `clustering` exist as separate repos and would each need their own
  container.

#### History: why jina-v3 was replaced

The previous model was `jinaai/jina-embeddings-v3`, and **it never ran**.
TEI cannot load it, for three independent reasons: its `config.json` has no
`model_type` (upstream's does not either, so this was not a broken
download), it uses `position_embedding_type: rotary` where TEI's Candle
backend accepts only `absolute`, `alibi`, or `rope`, and its `modules.json`
uses a `custom_st.Transformer` module TEI cannot parse. TEI's supported-model
list names JinaBERT for v2 only. The container crash-looped from the day it
was deployed. v5 resolves all three: it is a plain Qwen3 architecture with a
normal `model_type` and the task adapter merged into the base weights.

## Adding or removing a model

1. Download (or delete) the GGUF in `/opt/docker/ai/models/` on `max`. The
   filename must match exactly what you put in `ai_models`.
2. Edit `roles/ai/defaults/main.yml`:
   - Add or remove an entry in the `ai_models` list. Mirror the shape of the
     existing entries (`name`, `file`, `args`, optional `ttl`, `aliases`).
   - Use `aliases` to expose friendly names (`qwen3.8:27b`,
     `gpt-oss:20b`, etc.) that OpenWebUI and Ollama clients reach for.
3. Update this file to keep the catalogue + rationale honest.
4. Re-run `ansible-playbook deploy/ai.yml`. The llama-swap config template
   re-renders and the handler recreates the stack; llama-swap reloads its
   config on container restart.
5. Smoke-test through OpenWebUI. From a `192.168.1.X` LAN client,
   `curl -fsS http://192.168.1.100:11434/v1/models | jq` should list the
   active models. See [AI access](README.md#llama-swap-access) for network access.
