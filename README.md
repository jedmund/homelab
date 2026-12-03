# Homelab

Ansible configuration for the homelab hosts, container stacks, and native
macOS services. Ansible manages deployment files and host configuration.
Komodo uses the generated Compose files for selected application deployments.

## Start here

| Task | Reference |
| --- | --- |
| Set up a checkout, deploy, or diagnose a failure | [Operations](docs/operations.md) |
| Create or update vault files | [Secrets](docs/secrets.md) |
| Contribute changes and prepare a PR | [Contributing](CONTRIBUTING.md) |
| Add a service or change a role | [Conventions](CONVENTIONS.md) |
| Work on the repository with a coding agent | [Agent instructions](AGENTS.md) |
| Configure Komodo Resource Sync or review apps | [Komodo](komodo/README.md) |
| Check backup coverage and recovery requirements | [Backup](roles/backup/README.md) |
| Recover a deployment that predates the retired migrations | [Migration record](docs/retired-migrations.md) |

## Hosts

Assignments are defined in [inventory/hosts.yml](inventory/hosts.yml).

| Host | Managed workloads |
| --- | --- |
| `nuc-mini` | Gateway, application stacks, GitLab, Komodo Core, backups, Linux agent tooling |
| `max` | GPU inference, Linux CI runner, emulator streaming, Komodo Periphery |
| `mac-mini` | Native macOS runner, Paseo daemon, monitoring, Komodo Periphery |
| `gaming-pc` | CachyOS desktop: Beszel agent and Komodo Periphery only |
| `ryzen` | Shared data services (MusicBrainz, Photon, Valhalla, Overpass, Protomaps, Kiwix) on LAN ports, Beszel agent, Komodo Periphery |
| `dokploy-vm` | Dokploy guest, provisioned separately through `dokploy_host` |

`mac-mini` belongs to `compute_servers` but skips Linux Docker prerequisites.
The monitoring play still includes it. `gaming-pc` also skips prerequisites,
and the monitoring play skips it because Netdata supports only Debian and
macOS here; its host setup is manual. Inventory membership describes desired
placement; it does not report whether a service is running.

## Common commands

Run these from the repository root after completing [setup](docs/operations.md#setup).

```sh
make check
make -C deploy list
make -C deploy check STACK=prowlarr
make -C deploy prowlarr
```

`make check` runs static checks. `make -C deploy check` connects to the target
host in Ansible check mode. A successful check-mode run is not a deployment
or an application health check.

```sh
make deploy-infra-gateway
make deploy-all-check
make deploy-all
```

The gateway command deploys Traefik, PocketID, TinyAuth, Line, OpenSpeedTest,
and ddclient in that order. The full deployment follows
[deploy/all.yml](deploy/all.yml), including prerequisites and routine stacks.
Explicit bootstrap and GPU-profile workflows are listed in
[Operations](docs/operations.md#explicit-workflows).

## Repository layout

| Path | Contents |
| --- | --- |
| [deploy/](deploy/) | Per-stack playbooks, the full deployment, and a per-stack Makefile |
| [roles/](roles/) | Defaults, tasks, templates, handlers, and service-specific runbooks |
| [inventory/hosts.yml](inventory/hosts.yml) | Hosts, connection settings, and group membership |
| [group_vars/](group_vars/) | Shared and per-group settings; local vault files are ignored by Git |
| [komodo/stacks.toml](komodo/stacks.toml) | Komodo Stack, Action, and user-group declarations |
| [requirements.yml](requirements.yml) | Ansible collection dependencies |
| [ansible.cfg](ansible.cfg) | Inventory, role path, vault password path, and connection defaults |
| [Makefile](Makefile) | Setup, validation, deployment, and maintenance commands |

`deploy/group_vars` is a symlink to `../group_vars`. It allows playbooks under
`deploy/` to load the repository's group variables.

Most container roles write to `/opt/docker/<stack_name>`. The role's defaults
and tasks define the actual path. For example, Kibble retains
`/opt/docker/feederhub`, and MusicBrainz uses an upstream checkout with a
merged Compose file.

## Service runbooks

[Pocket ID](roles/pocketid/README.md) documents OIDC provider updates and rollback.

[FlareSolverr](roles/flaresolverr/README.md) provides the private challenge-solving API.
[Logs and metrics](roles/logging/README.md) covers the NAS-backed log store,
Prometheus, Grafana dashboards, UniFi collection, and
[host collectors](roles/vector/README.md).

Use `make -C deploy list` for the current playbook list. The following roles
have additional operating instructions:

| Area | Runbooks |
| --- | --- |
| Applications | [Stereo](roles/stereo/README.md), [Aurral](roles/aurral/README.md), [BentoPDF](roles/bentopdf/README.md), [Dawarich](roles/dawarich/README.md), [Degoog](roles/degoog/README.md), [Degoog 4play](roles/degoog_4play/README.md), [Granblue](roles/granblue/README.md), [HuggingHack](roles/hugginghack/README.md), [Inbox Zero](roles/inboxzero/README.md), [Kaneo](roles/kaneo/README.md), [Kaneo inspections](roles/kaneo_inspection/README.md), [Karakeep](roles/karakeep/README.md), [Kiwix](roles/kiwix/README.md), [Kizuna](roles/kizuna/README.md), [Mastodon](roles/social/README.md), [n8n](roles/n8n/README.md), [phpBB](roles/phpbb/README.md), [Protomaps](roles/protomaps/README.md), [Vane](roles/vane/README.md) |
| Media | [Downloads](roles/downloads/README.md), [Multi-Scrobbler](roles/multi_scrobbler/README.md), [MusicBrainz](roles/musicbrainz/README.md), [Plex](roles/plex/README.md), [RomM](roles/romm/README.md), [SABnzbd](roles/downloads/sabnzbd.md) |
| Geospatial | [Geo refresh](roles/geo_refresh/README.md), [Overpass](roles/overpass/README.md), [Photon](roles/photon/README.md), [Valhalla](roles/valhalla/README.md) |
| Feeders | [Kibble](roles/kibble/README.md), [Petlibro](roles/petlibro/README.md) |
| Infrastructure | [Backup](roles/backup/README.md), [Dokploy](roles/dokploy/README.md), [Crash capture on max](roles/crash_capture/README.md), [Docker boot recovery](roles/docker/NOTES.md), [fastfetch](roles/fastfetch/README.md), [Gatus](roles/gatus/README.md), [Periphery](roles/infra_periphery/README.md), [GitLab upgrades](roles/gitlab/GITLAB_UPGRADE.md), [GitLab Runner on max](roles/development_linux/README.md), [GitLab Runner on mac-mini](roles/development_macos/README.md) |
| GPU inference | [AI](roles/ai/README.md), [Model catalogue](roles/ai/MODELS.md), [vLLM](roles/vllm/README.md), [SGLang experiments](roles/sglang/README.md), [GPU host tools](roles/gpu_tools/README.md), [Model storage](roles/model_storage/README.md) |
| Agent tooling | [Linux agent tooling](roles/agents_linux/README.md) |

See the [local inference upgrade plan](docs/inference-upgrade-plan.md) for the
ordered runtime, prompt-cache, and model experiments on `max`, and the
[CI performance report](docs/ci-performance-2026-09-22.md) for why CI on that
host was slow, what changed, and what it implies for the next hardware
purchase. The [power event record](docs/max-power-events-2026-10.md) covers the
unexplained outages on `max` from September 2026 and how they are monitored.
The [hardware and inference report](docs/max-hardware-and-inference-report-2026-10-11.md)
consolidates the October investigation, CPU and memory options, and Local
Inference Lab model requirements and benchmarks.

Historical upgrade reports and experimental notes describe the configurations
and dates they record. Use role defaults and inventory for the current
configuration.

Minecraft deployment and recovery: [Minecraft runbook](roles/minecraft/README.md).
