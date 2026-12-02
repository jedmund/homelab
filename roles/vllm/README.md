# vLLM

GLM 5.3 Flash Spark on `max`, published at port `11438` with API model name
`GLM-5.3-Flash`, is the default for `make deploy-ai-split`. DeepSeek V4 Flash
remains available on port `11437` with API model name `DeepSeek-V4-Flash`.
The role renders the Compose file and creates cache directories. Model startup
remains an explicit Compose profile action.

Model services use `restart: unless-stopped`, so the model that was running
when `max` went down starts again at boot. A model stopped with
`docker compose stop` or removed with `docker compose down` stays down. Set
`restart: "no"` on a `vllm_models` entry to keep that model manual. The policy
also restarts a model after a crash, and each failed load can take several
minutes, so check `RestartCount` when a model keeps reloading.

## Runtime and model

The `deepseek-v4-flash-0731` profile uses Karmic Kraken beta assembly
`20260920-22f3f98b065ed8de`, pinned by digest in
[defaults](defaults/main.yml). Its unified image entrypoint selects the
`ds4-flash` profile and `rtx-pro-6000-pcie` hardware settings. Native arguments
in `command` override those defaults. It does not use the older
`serve-ds4-flash.sh` entrypoint or its `TP_SIZE`/`DSPARK_TOKENS` aliases.

The checkpoint and code revision are pinned to
`deepseek-ai/DeepSeek-V4-Flash-0731` at
`9e165c30e2704aec5d9d593cce3eebd58bbef1cb`. Preserve that snapshot; the cache's
`main` ref may point to another revision. The image's DSpark profile pins its
draft revision to the same snapshot; verify this through `--print-config`
when updating the image.

| Setting | Configured value |
| --- | --- |
| GPU pair | Max-Q GPUs 0 and 1, ordered by PCI bus |
| Parallelism | TP2, DCP1 |
| Speculation | DSpark, five draft tokens |
| Active request limit | 4 |
| Maximum context | 131,072 tokens |
| Batched token budget | 4,096 |
| GPU memory fraction | 0.975 |
| External cache | Disabled (`CACHE_MODE=vram`) |
| Sampling defaults | Temperature 1, top-p 1 |

The upstream model profile supplies thinking/high reasoning, FP8 attention KV,
B12X attention/MoE, prefix caching, and model-specific graph settings. Check
the effective configuration and actual outputs after updates. The older
Gilded image's reported K7 problems are historical observations; they do not
establish the behavior of every later runtime. This deployment retains K5.

See the [upstream model guide](https://github.com/local-inference-lab/rtx6kpro/blob/master/models/deepseek-v4-flash.md)
and [shared launcher guide](https://github.com/local-inference-lab/rtx6kpro/blob/master/docs/unified-vllm-docker.md).
The selected channel is a pre-release and requires local serving validation.

## Deploy and inspect

Follow [Operations](../../docs/operations.md) and scope the deployment to vLLM.
The host requires a CUDA 13.4-capable NVIDIA driver for this image's native
compilation. See [GPU host maintenance](../gpu_tools/README.md).

```sh
# On the control machine: render configuration; this starts no model.
make deploy-vllm
```

On `max`:

```sh
cd /opt/docker/vllm
docker compose --profile deepseek-v4-flash-0731 config --quiet
docker compose --profile deepseek-v4-flash-0731 pull
docker compose --profile deepseek-v4-flash-0731 up -d
docker compose --profile deepseek-v4-flash-0731 logs -f
curl -fsS http://127.0.0.1:11437/health
curl -fsS http://127.0.0.1:11437/v1/models
```

First K5 startup took about 7.5 minutes for compilation and warmup. The
profile allows ten minutes for startup before counting healthcheck failures;
readiness still requires a successful HTTP response. Read startup logs while
health checks are pending. Confirm the served name,
revision, context, GPU placement, and shared KV capacity. Request slots share
KV memory; four slots do not imply four full-size contexts fit simultaneously.
Test chat, structured JSON, tool calls, code, and long prompts before accepting
an image. Verify LAN reachability and repeat checks after a restart.

The image supports `--print-config` without loading weights. Use the same
profile, environment and native arguments as the rendered service to inspect
its effective launch. For a target-only diagnostic, override `--mode dspark`
with `--mode off --draft-tokens 0` in a temporary Compose command override
while retaining the other arguments. Positive draft tokens conflict with off mode. Restore the normal command before measuring K5 performance.

`make deploy-ai-split` starts GLM 5.3 Flash Spark by default and redeploys the
AI stack. Use the vLLM-only workflow for a runtime upgrade that should preserve
other GPU services.

## GLM 5.3 Flash Spark default

`glm-5.3-flash-spark` uses the same pinned runtime image and the dedicated
`glm53-spark-tp2` preset. The checkpoint is
`local-inference-lab/GLM-5.3-Flash-NVFP4-Spark`, revision
`a608241037e4c2565356bff7ca293f2133888f88`. Target, code, and MTP revisions
are pinned. The API name is `GLM-5.3-Flash` on port `11438`.

The preset supplies TP2/DCP2, MTP3, four request slots, a 3,072-token prefill
budget, FP8 KV, and the two-card memory allocation. Context length is selected
by the runtime from available capacity. Sampling defaults are temperature 1
and top-p .95, with high reasoning.
Its compiler cache is `/opt/docker/vllm/cache/glm53-spark-22f3f98b`.
On September 21, with GPU-only prefix caching, auto-fitting selected 950,272
context tokens and reported 953,418 shared KV tokens. Tests covered up to 120K,
including four concurrent requests. First startup took about 8.7 minutes; a
cached restart took 4.7 minutes. These observations are recorded in the
[GLM setup report](../../docs/inference-glm-setup-2026-09-21.md).
See the [upstream two-card recipe](https://github.com/local-inference-lab/rtx6kpro/blob/master/models/glm-5.3-flash-spark-tp2.md).

### Prefix cache

All requests share one GPU KV pool. When concurrent long conversations exceed
it, they evict each other's cached prefixes. With GPU-only caching, each turn
then recomputes the evicted part of its prompt. On November 3, two sessions of
about 746K and 518K tokens did this and took 90 to 110 seconds per turn.

GLM therefore uses the upstream LMCache setting (`CACHE_MODE=lmcache`). It keeps
up to 16 GiB of text prefixes in host RAM and 64 GiB on disk under
`/opt/docker/vllm/cache/glm53-spark-22f3f98b/lmcache`. Evicted prefixes are
restored instead of recomputed, and the disk tier survives restarts. The cache
service runs inside the model container on ports 21438 to 21440 and is not
published. Upstream reports these effects for this checkpoint revision:

- context capacity falls to about 897,000 tokens;
- image-bearing requests use only the GPU prefix cache;
- a 520K-token prompt restored in 1.66 seconds instead of 70 seconds;
- decode throughput is unchanged.

Upstream also reports a startup refusal caused by a stale LMCache RAM arena
after an unclean exit. If startup fails that way, confirm that no process holds
the arena before moving it aside. Do not delete cache data to recover. To return
to GPU-only caching, set `CACHE_MODE: vram`, remove the `LMCACHE_*` variables,
render the role, and recreate the GLM service.

Download once on `max` using the installed HF CLI. The pinned snapshot is
about 188 GB; reserve additional space for runtime caches:

```sh
~/.local/bin/hf download local-inference-lab/GLM-5.3-Flash-NVFP4-Spark \
  --revision a608241037e4c2565356bff7ca293f2133888f88 \
  --cache-dir /mnt/storage/models/huggingface/hub
```

Both models occupy GPUs 0 and 1. Run only one at a time; do not use
`--profile all up`. Switch on `max` after rendering with `make deploy-vllm`:

```sh
cd /opt/docker/vllm
docker compose --profile deepseek-v4-flash-0731 stop deepseek-v4-flash-0731
docker compose --profile glm-5.3-flash-spark up -d --pull never glm-5.3-flash-spark
curl -fsS http://127.0.0.1:11438/health
curl -fsS http://127.0.0.1:11438/v1/models
```

Wait for readiness before using the API. To return to DeepSeek:

```sh
cd /opt/docker/vllm
docker compose --profile glm-5.3-flash-spark stop glm-5.3-flash-spark
docker compose --profile deepseek-v4-flash-0731 up -d --pull never deepseek-v4-flash-0731
curl -fsS http://127.0.0.1:11437/health
```

The split deployment workflow defaults to `glm-5.3-flash-spark` and stops other
running vLLM model profiles before starting it. To select DeepSeek instead:

```sh
ansible-playbook deploy/ai_split.yml -e ai_gpu_mode=split -e ai_split_vllm_profile=deepseek-v4-flash-0731
```

This also redeploys the AI stack. Normal `deploy/all.yml` applies the AI role
in split mode and does not render or switch vLLM profiles. The pinned model
profiles are preserved by subsequent vLLM renders.

## Komodo health monitoring

The `vllm` Stack in [Komodo](../../komodo/stacks.toml) excludes the inactive
`deepseek-v4-flash-0731` service with `ignore_services`. GLM remains monitored.
Komodo otherwise counts an exited alternative profile against the stack state,
even when the selected model is healthy.

When switching to DeepSeek, change the exclusion to `glm-5.3-flash-spark` in
the repository declaration and the live Komodo Stack configuration. Restore
`deepseek-v4-flash-0731` when switching back to GLM. Keep the active model
included in monitoring. Review the Resource Sync preview before reconciling;
the monitoring change does not require restarting either model.

## Storage and networking

The mounts are:

- `/mnt/storage/models/huggingface` for model weights, on the
  [model storage](../model_storage/README.md) drive.
  `/home/justin/.cache/huggingface` links to it.
- `/home/justin/.cache/deepseek` for the broader existing cache mount.
- `/opt/docker/vllm/cache/ds4-karmic-22f3f98b` for the new runtime/compiler cache.
- `/opt/docker/vllm/cache/ds4-v20-r15` retained for the prior runtime.

The service uses host IPC, `gpus: all`, and `CUDA_VISIBLE_DEVICES=0,1`.
GPU 2 belongs to llama-swap and the AI side services. Preserve
`amd_iommu=pt iommu=pt` on the host. Port publication remains `11437:11437`;
switching to host networking requires a separate firewall review.

On a replacement host, stage the pinned checkpoint with an installed HF CLI:

```sh
hf download deepseek-ai/DeepSeek-V4-Flash-0731 --revision 9e165c30e2704aec5d9d593cce3eebd58bbef1cb
```

Check available storage first. Do not prune the old image, model snapshot,
or compiler cache while validating its replacement.

## Recovery

Before replacing an image, save the working Compose file with its image
reference pinned by digest. Keep its absolute mounts and project name. The
September 21 pre-upgrade file is stored on `max` at
`/home/justin/.cache/inference-upgrade/20260921/vllm-r15-rollback.compose.yaml`.
It preserves Gilded Gnosis r15, the same model snapshot, and the old cache.

To restore that recorded configuration on `max`:

```sh
cd /opt/docker/vllm
docker compose --profile deepseek-v4-flash-0731 stop deepseek-v4-flash-0731
sudo cp /home/justin/.cache/inference-upgrade/20260921/vllm-r15-rollback.compose.yaml compose.yaml
docker compose --profile deepseek-v4-flash-0731 up -d --pull never
```

Repeat readiness, output, and LAN checks. Restore the matching repository
configuration before another Ansible render, or it will overwrite the rollback.
A saved configuration is not proof of successful recovery; record the result
when rollback is exercised.

For CUDA error 803 after a host driver upgrade, see the
[generated compatibility-library repair](../gpu_tools/README.md#existing-containers-after-a-driver-change).

## Clients and records

The Linux agent clients default to `vllm-max/GLM-5.3-Flash` at port 11438
and advertise 950,272 context tokens. Client configuration and profile switching
are described in the [agent tooling runbook](../agents_linux/README.md).
Client-selected reasoning effort and interactive workflows require separate
validation.

- [GLM setup and checkout synchronization](../../docs/inference-glm-setup-2026-09-21.md)
- [Runtime upgrade and validation](../../docs/inference-runtime-upgrade-2026-09-21.md)
- [Original R580/r15 baseline](../../docs/inference-baseline-2026-09-21.md)
- [Driver and kernel maintenance](../../docs/inference-driver-upgrade-2026-09-21.md)
- [Ordered inference upgrade plan](../../docs/inference-upgrade-plan.md)
