# Secrets

Vault files are local configuration. Git ignores `**/vault.yml`; a clone does
not contain the credentials needed to deploy an existing installation.

## File placement

Store shared host credentials in `group_vars/compute_servers/vault.yml` and
service credentials in `group_vars/<inventory-group>/vault.yml`.
The group must exist in [inventory](../inventory/hosts.yml), and the target
host must belong to it. Use the inventory group, which can differ from the
role name: Beszel agents use `group_vars/beszel_agents/vault.yml`.

Ansible combines variables from all groups assigned to a host. Group vaults
are an organizational boundary, not isolated credential stores. For example,
the backup role reads database credentials from other groups on `nuc-mini`.
Avoid defining different values for the same variable in overlapping groups.

The gateway has separate groups and vaults for `traefik`, `pocketid`,
`tinyauth`, `line`, and `ddclient`. There is no current `infra_gateway` group.
OpenSpeedTest has no secret inputs in its current role.
Overpass, Protomaps, and Kiwix have no secret inputs and no vault files.
Photon and Valhalla also have no secret inputs or vault files. They are private
services on the host's internal Docker network.

## Create and edit

After configuring the password file with `make setup`, create a new vault:

```sh
mkdir -p group_vars/traefik
ansible-vault create group_vars/traefik/vault.yml
```

Edit an existing vault:

```sh
make edit-vault FILE=group_vars/traefik/vault.yml
```

`edit-vault` does not create a missing file. The default password path is
`~/.ansible-vault-pass`, configured in `ansible.cfg`. Preserve both the encrypted
vaults and their recovery credentials outside this checkout.

Use the exact variable names expected by the role. A `vault_` input often maps
to a differently named runtime variable in defaults. Do not rotate persistent
application encryption keys as part of routine deployment or image updates.

## Local variable files

`local_*.yml` files under `group_vars/<inventory-group>/` are gitignored local
overrides for machine-specific values that are not vault credentials. Git
ignores them, but lint still parses them as YAML: start the file with the
`---` document marker so `make lint` passes. Credentials belong in the group's
encrypted `vault.yml`, never in a plaintext local file.

## Service inputs

### group_vars/logging/vault.yml

The [logging runbook](../roles/logging/README.md#inputs-and-deployment) lists
the persistent Grafana and dedicated S3 credentials. Use
`vault_logging_admin_password`, `vault_logging_garage_rpc_secret`,
`vault_logging_s3_access_key`, and `vault_logging_s3_secret_key`.
Native PocketID login requires `vault_logging_oidc_client_id` and
`vault_logging_oidc_client_secret`. Register the callback
`https://logs.atelier.house/login/generic_oauth` and restrict the client to
the `sysadmins` group before deployment.
UniFi metrics reuse `vault_unifi_password` from
`group_vars/agents_linux/vault.yml` for the existing read-only controller
account; do not create a second copy in the logging vault.
UNAS consoles use their own local monitoring accounts. For the shared account,
set `vault_logging_unas_username` and `vault_logging_unas_password` in the
logging vault, then enable `logging_unas_enabled`.

The logging CA and collector TLS keys are generated once on the logging host,
stored with private permissions, and included in encrypted host backups.

The tables below cover common deployment inputs. The role's defaults,
assertions, and templates define the complete set and whether each value is
required. A `default('')` expression does not by itself make a value optional.
Service runbooks contain callbacks and first-deployment ordering where needed.

### group_vars/compute_servers/vault.yml

Shared secrets used by multiple stacks.

| Variable | Description |
| --- | --- |
| `atelier_resend_api_key` | Resend SMTP API key for `atelier.house` senders (used by Dawarich, Gatus, and Kaneo) |
| `fireplace_resend_api_key` | Resend SMTP API key for `fireplace.cafe` senders (used by Mastodon and phpBB) |
| `gitlab_cache_s3_access_key_id` | GitLab CI cache Garage S3 access key (shared by the nuc-mini and max runners) |
| `gitlab_cache_s3_secret_access_key` | GitLab CI cache Garage S3 secret key |

### group_vars/degoog/vault.yml

| Variable | Description |
| --- | --- |
| `vault_degoog_settings_password` | Degoog settings password; required to manage engines and extensions |
| `vault_degoog_4play_password` | Password embedded in the private 4play transport WebSocket path |

### group_vars/stereo/vault.yml

Stereo pulls CI-built images. Deployment, proxy trust, and encryption-key
requirements are documented in the [role runbook](../roles/stereo/README.md).

| Variable | Description |
| --- | --- |
| `stereo_apple_music_team_id` | Apple Music API team ID |
| `stereo_apple_music_key_id` | Apple Music API key ID |
| `stereo_apple_music_private_key` | Apple Music API private key |
| `stereo_discogs_token` | Discogs API token |
| `stereo_lastfm_api_key` | Last.fm API key for track popularity; optional, popularity lookups stay idle while it is unset |
| `vault_stereo_registry_username` | GitLab deploy-token username with `read_registry` access |
| `vault_stereo_registry_password` | GitLab deploy-token password |
| `vault_stereo_oidc_client_id` | PocketID client ID |
| `vault_stereo_oidc_client_secret` | PocketID client secret |
| `vault_stereo_user_secret_encryption_key` | Persistent canonical base64 of 32 random bytes; preserve across deployments |
| `vault_stereo_postgres_password` | Password for the `stereo` Postgres role; generate with `openssl rand -hex 32`. Also read by the backup role for the nightly `pg_dump` |

### group_vars/aurral/vault.yml

Aurral is deployed at `https://aurral.atelier.house` with native PocketID
OIDC. See the [Aurral deployment runbook](../roles/aurral/README.md) for its
first-run order, storage paths, and integration checks.

| Variable | Description |
| --- | --- |
| `vault_aurral_oidc_client_id` | PocketID confidential-client ID |
| `vault_aurral_oidc_client_secret` | PocketID confidential-client secret |
| `vault_aurral_oidc_admin_users` | YAML list of PocketID `preferred_username` values promoted to Aurral admin |

Register this exact PocketID callback before deploying:
`https://aurral.atelier.house/sso/callback`.

### group_vars/backup/vault.yml

| Variable | Description |
| --- | --- |
| `borg_passphrase` | Passphrase for the Borg repository |
| `borg_healthchecks_url` | Monitoring ping URL |

Keep a recovery copy of the passphrase outside the repository and backup
host. Other database credentials come from the application groups assigned
to `nuc-mini`. See [Backup](../roles/backup/README.md).

### group_vars/beszel_agents/vault.yml

Deploy the hub before the agents. Configure its PocketID provider in the
application with callback `https://beszel.atelier.house/api/oauth2-redirect`.
The role does not provision the provider; `beszel_disable_password_auth`
defaults to true, so verify that the login method is configured for the
installation.

Create or enable a permanent universal token under `/settings/tokens` in the
hub. Obtain the public key from its generated agent command, store both values
below, then run `make deploy-beszel-agents`.

| Variable | Description |
| --- | --- |
| `vault_beszel_agent_key` | Hub public key from Beszel's generated agent command |
| `vault_beszel_agent_token` | Permanent universal token for agent WebSocket registration |

### group_vars/dawarich/vault.yml

| Variable | Description |
| --- | --- |
| `dawarich_db_password` | Dawarich PostgreSQL password |
| `dawarich_secret_key_base` | Rails secret key base |
| `dawarich_oidc_client_id` | Dawarich OIDC client ID |
| `dawarich_oidc_client_secret` | Dawarich OIDC client secret |

### group_vars/ddclient/vault.yml

| Variable | Description |
| --- | --- |
| `ddclient_cloudflare_email` | Cloudflare account email |
| `ddclient_cloudflare_api_token` | Cloudflare Global API Key used with the account email; the variable name is historical |

### group_vars/development_linux/vault.yml

| Variable | Description |
| --- | --- |
| `gitlab_runner_linux_auth_token` | GitLab Runner auth token (max-docker) |
| `gitlab_runner_linux_large_auth_token` | GitLab Runner auth token (max-docker-large); optional, the large runner entry is omitted until set |

### group_vars/development_macos/vault.yml

| Variable | Description |
| --- | --- |
| `gitlab_runner_macos_auth_token` | GitLab Runner auth token (mac-mini-xcode) |

### group_vars/gitlab/vault.yml

| Variable | Description |
| --- | --- |
| `gitlab_initial_root_password` | GitLab initial root password (auto-generated if empty) |
| `gitlab_oidc_client_id` | GitLab OIDC client ID (PocketID) |
| `gitlab_oidc_client_secret` | GitLab OIDC client secret (PocketID) |
| `gitlab_runner_auth_token` | GitLab Runner auth token (nuc-mini-docker) |
| `gitlab_cache_garage_rpc_secret` | CI cache Garage RPC secret (nuc-mini only) |
| `gitlab_cache_garage_admin_token` | CI cache Garage admin API token (nuc-mini only) |
| `renovate_gitlab_token` | Renovate bot GitLab personal access token |
| `renovate_github_token` | Renovate GitHub token (optional, for rate limits) |

After the first GitLab deployment, run the staged
`/opt/docker/gitlab/ci_cache_bootstrap.sh` on `nuc-mini` to initialize Garage's
layout and `ci-cache` bucket. Follow the script's credential instructions;
store the shared S3 access key and secret in the `compute_servers` vault.
The script source is [ci_cache_bootstrap.sh](../roles/gitlab/files/ci_cache_bootstrap.sh).

Without a configured access key, the runners use local caches. The role sets
an object-expiry lifecycle using `gitlab_cache_s3_expiry_days` (default 14).

### group_vars/downloads/vault.yml

Setup is in the [role runbook](../roles/downloads/README.md#prerequisites).

| Variable | Description |
| --- | --- |
| `vault_gluetun_wireguard_private_key` | `PrivateKey` from a ProtonVPN WireGuard configuration created with NAT-PMP (port forwarding) |
| `vault_gluetun_control_server_api_key` | API key for gluetun's control server, at least 32 characters. Used by qBittorrent's port sync and slskd in the same stack |

The earlier ExpressVPN inputs (`gluetun_vpn_provider`, `gluetun_vpn_type`,
`gluetun_openvpn_user`, `gluetun_openvpn_password`, `gluetun_server_countries`)
are no longer read and can be removed. The server country is
`gluetun_vpn_server_countries` in the role defaults.

### group_vars/granblue/vault.yml

Setup and the cookie seeding are in the [role runbook](../roles/granblue/README.md).

| Variable | Description |
| --- | --- |
| `vault_granblue_wireguard_private_key` | `PrivateKey` from the stack's ProtonVPN WireGuard configuration |
| `vault_granblue_gacha_rates_api_token` | `GACHA_RATES_TOKEN` of the granblue.team API |
| `vault_granblue_gacha_rates_game_uid` | User id of the game account the rates are read with |
| `vault_granblue_gacha_rates_alert_webhook` | Optional Discord webhook for failed fetches |

### group_vars/homebox/vault.yml

| Variable | Description |
| --- | --- |
| `homebox_oidc_client_id` | Homebox OIDC client ID |
| `homebox_oidc_client_secret` | Homebox OIDC client secret |

### group_vars/hugginghack/vault.yml

Use the [HuggingHack runbook](../roles/hugginghack/README.md) for PostgreSQL,
PocketID, and optional Hugging Face credentials, callbacks, and storage setup.

### group_vars/immich/vault.yml

| Variable | Description |
| --- | --- |
| `immich_db_password` | Immich PostgreSQL password |

### group_vars/inboxzero/vault.yml

Inbox Zero is deployed at `https://mail.atelier.house` with Pocket ID SSO,
Gmail via Google OAuth and Pub/Sub, and local models through the Open WebUI
API. See the [role runbook](../roles/inboxzero/README.md) for the external
setup order (Google Cloud, PocketID, Open WebUI, Resend) and verification
steps. All generated values use `openssl rand -hex 32` unless noted.

| Variable | Description |
| --- | --- |
| `vault_inboxzero_postgres_password` | Password for the `inboxzero` Postgres role; also read by the backup role for the nightly `pg_dump` |
| `vault_inboxzero_redis_password` | Redis password (hex, required by the entrypoint-free health check and connection URLs) |
| `vault_inboxzero_redis_http_token` | Bearer token for the serverless-redis-http proxy |
| `vault_inboxzero_auth_secret` | Better Auth session secret |
| `vault_inboxzero_email_encrypt_secret` | OAuth token encryption secret; persistent, do not rotate casually |
| `vault_inboxzero_email_encrypt_salt` | OAuth token encryption salt; persistent, do not rotate casually |
| `vault_inboxzero_internal_api_key` | Internal API secret |
| `vault_inboxzero_api_key_salt` | External API key hash salt (required while the external API is enabled) |
| `vault_inboxzero_cron_secret` | Bearer secret for the scheduled-task endpoints |
| `vault_inboxzero_google_client_id` | Google Cloud OAuth client ID |
| `vault_inboxzero_google_client_secret` | Google Cloud OAuth client secret |
| `vault_inboxzero_google_pubsub_topic_name` | Full Pub/Sub topic name (`projects/<project>/topics/<topic>`) |
| `vault_inboxzero_google_pubsub_verification_token` | Token the Pub/Sub push subscription sends to `/api/google/webhook` |
| `vault_inboxzero_openwebui_api_key` | Open WebUI API key (Settings > Account) used as the LLM API key |
| `vault_inboxzero_resend_api_key` | Resend API key for transactional email (digests, reminders, briefs, sign-in codes) |
| `vault_inboxzero_oidc_client_id` | PocketID OIDC client ID |
| `vault_inboxzero_oidc_client_secret` | PocketID OIDC client secret |

### group_vars/infra_core/vault.yml

| Variable | Description |
| --- | --- |
| `komodo_db_username` | MongoDB username |
| `komodo_db_password` | MongoDB password |
| `komodo_init_admin_username` | Initial admin username |
| `komodo_init_admin_password` | Initial admin password |
| `komodo_jwt_secret` | JWT signing secret |
| `komodo_passkey` | Passkey for periphery authentication |
| `komodo_webhook_secret` | Webhook signing secret |
| `komodo_oidc_client_secret` | OIDC client secret (if using SSO) |

### group_vars/infra_periphery/vault.yml

| Variable | Description |
| --- | --- |
| `komodo_passkey` | Periphery auth passkey (must equal infra_core's `komodo_passkey`) |

### group_vars/kaneo/vault.yml

Use the complete schema in the [Kaneo runbook](../roles/kaneo/README.md).
It covers PostgreSQL, Redis, session and SCM encryption keys, registry access,
PocketID, GitHub App, GitLab OAuth, and Garage credentials. Garage access keys
are provisioned after its initial deployment.

### group_vars/karakeep/vault.yml

| Variable | Description |
| --- | --- |
| `karakeep_meili_master_key` | Meilisearch master key |
| `karakeep_nextauth_secret` | NextAuth session secret |
| `karakeep_oauth_client_id` | Karakeep OIDC client ID |
| `karakeep_oauth_client_secret` | Karakeep OIDC client secret |
| `karakeep_openai_api_key` | OpenAI API key (for AI features) |

### group_vars/kibble/vault.yml

Kibble retains `vault_feederhub_*` input names. See the
[Kibble runbook](../roles/kibble/README.md) and
[defaults](../roles/kibble/defaults/main.yml) for registry, feeder, and optional
Garage credentials.

### group_vars/kizuna/vault.yml

Use the [Kizuna runbook](../roles/kizuna/README.md) and
[role defaults](../roles/kizuna/defaults/main.yml) for registry, PostgreSQL,
Rails encryption, PocketID, Garage, Web Push, and optional integration
credentials. Preserve existing encryption keys and the Web Push key pair
when redeploying.

### group_vars/line/vault.yml

Line is built from the checkout configured by
[roles/line/defaults/main.yml](../roles/line/defaults/main.yml).
Its default PocketID callback is `https://atelier.house/auth/callback`.

| Variable | Description |
| --- | --- |
| `vault_line_admin_emails` | Comma-separated administrator email addresses |
| `line_oidc_client_id` | PocketID client ID |
| `line_oidc_client_secret` | PocketID client secret |
| `line_widget_token_key` | Optional widget-token key; the application falls back to the OIDC client secret |
| `line_reddit_client_id` | Optional Reddit integration |
| `line_twitch_client_id`, `line_twitch_client_secret` | Optional Twitch integration |
| `line_youtube_api_key` | Optional YouTube integration |
| `line_bart_api_key`, `line_bay_511_api_key` | Optional transit integrations |
| `line_github_oauth_client_id`, `line_github_oauth_client_secret` | Optional GitHub integration |

### group_vars/matrix/vault.yml

The Matrix stack renders Synapse, MAS, PostgreSQL, TURN, and LiveKit settings.
Use the secret references in [defaults](../roles/matrix/defaults/main.yml) and
[templates](../roles/matrix/templates/) for the complete set. This includes
`synapse_db_password` and `mas_db_password`, also used by the backup role.

### group_vars/miniflux/vault.yml

| Variable | Description |
| --- | --- |
| `miniflux_admin_password` | Admin password |
| `miniflux_db_password` | PostgreSQL password |
| `miniflux_oauth2_client_id` | Miniflux OIDC client ID |
| `miniflux_oauth2_client_secret` | Miniflux OIDC client secret |
| `fivefilters_admin_password` | FiveFilters admin password |

### group_vars/musicbrainz/vault.yml

| Variable | Description |
| --- | --- |
| `musicbrainz_replication_token` | MetaBrainz access token for the live replication feed |
| `musicbrainz_healthchecks_url` | Dedicated Healthchecks.io ping URL for the daily replication job |

Configure the Healthchecks check for `0 3 * * *` UTC with six hours of grace.
The role requires both values and renders them as `0600` Docker secret files.
See the [MusicBrainz runbook](../roles/musicbrainz/README.md).

### group_vars/geo_refresh/vault.yml

| Variable | Description |
| --- | --- |
| `geo_refresh_healthchecks_url` | Dedicated Healthchecks.io ping URL for the Overpass and Valhalla refresh job |

Configure the Healthchecks check for `0 1 1,15 * *` in `America/Los_Angeles` with
24 hours of grace. The role requires the value before it enables the timer. The
SSH key that max uses to reach ryzen is generated on max and is not in the vault.
See the [geo refresh runbook](../roles/geo_refresh/README.md).

### group_vars/multi_scrobbler/vault.yml

| Variable | Description |
| --- | --- |
| `multi_scrobbler_lze_token` | Local ListenBrainz-compatible ingress token for Stereo |
| `multi_scrobbler_plex_token` | Plex token |
| `multi_scrobbler_lastfm_api_key` | Last.fm API key |
| `multi_scrobbler_lastfm_api_secret` | Last.fm API secret |
| `multi_scrobbler_mb_contact` | MusicBrainz contact string |

### group_vars/n8n/vault.yml

| Variable | Description |
| --- | --- |
| `n8n_db_password` | n8n PostgreSQL password |
| `n8n_encryption_key` | n8n encryption key (optional if already initialized without one) |
| `n8n_instance_ai_model_api_key` | Open WebUI API key for the "n8n Assistant" user; the model the Assistant runs on |
| `n8n_sandbox_api_key` | How n8n authenticates to the sandbox API |
| `n8n_sandbox_runner_api_key` | How the sandbox API authenticates to the sandbox runner |
| `n8n_sandbox_registration_token` | Shared secret the sandbox runner registers with |

Generate the three `n8n_sandbox_*` values independently, for example with
`openssl rand -hex 32`. Redeploy the stack after changing them so the API,
runner, and n8n receive matching configuration.

### group_vars/obsidian_livesync/vault.yml

| Variable | Description |
| --- | --- |
| `obsidian_livesync_couchdb_user` | CouchDB admin user |
| `obsidian_livesync_couchdb_password` | CouchDB admin password |

### group_vars/open_webui/vault.yml

| Variable | Description |
| --- | --- |
| `open_webui_secret_key` | Open WebUI session secret |
| `open_webui_oauth_client_id` | Open WebUI OAuth client ID |
| `open_webui_oauth_client_secret` | Open WebUI OAuth client secret |

### group_vars/papra/vault.yml

| Variable | Description |
| --- | --- |
| `papra_auth_secret` | Papra authentication secret |
| `papra_oidc_client_id` | Papra OIDC client ID |
| `papra_oidc_client_secret` | Papra OIDC client secret |

### group_vars/plex/vault.yml

| Variable | Description |
| --- | --- |
| `plex_claim` | Plex claim token (optional, usually only needed for first bootstrap) |

### group_vars/phpbb/vault.yml

Setup, DNS, Resend verification, and the upgrade procedure are in the
[phpBB runbook](../roles/phpbb/README.md).

| Variable | Description |
| --- | --- |
| `vault_phpbb_db_password` | MariaDB application password |
| `vault_phpbb_db_root_password` | MariaDB root password; also read by the backup role's dump hook |
| `vault_phpbb_admin_password` | Founder account password; phpBB allows 8–30 characters |

### group_vars/pocketid/vault.yml

| Variable | Description |
| --- | --- |
| `pocketid_encryption_key` | Encryption key |

### group_vars/qui/vault.yml

| Variable | Description |
| --- | --- |
| `qui_oidc_client_id` | OIDC client ID |
| `qui_oidc_client_secret` | OIDC client secret |

### group_vars/romm/vault.yml

| Variable | Description |
| --- | --- |
| `romm_db_password` | MariaDB password |
| `romm_db_root_password` | MariaDB root password |
| `romm_auth_secret_key` | Authentication secret key |
| `romm_oidc_client_id` | OIDC client ID |
| `romm_oidc_client_secret` | OIDC client secret |
| `romm_db_user` | MariaDB username (optional override) |
| `romm_igdb_client_id` | IGDB API client ID (optional) |
| `romm_igdb_client_secret` | IGDB API client secret |
| `romm_steamgriddb_api_key` | SteamGridDB API key |
| `romm_mobygames_api_key` | MobyGames API key |
| `romm_screenscraper_user` | ScreenScraper username |
| `romm_screenscraper_password` | ScreenScraper password |
| `romm_retroachievements_api_key` | RetroAchievements API key |

### group_vars/slskd/vault.yml

Read by the [downloads](../roles/downloads/README.md) role, which deploys slskd.
The `slskd` inventory group exists only to load this file.

| Variable | Description |
| --- | --- |
| `slskd_slsk_username` | Soulseek username |
| `slskd_slsk_password` | Soulseek password |
| `slskd_web_username` | slskd web UI username |
| `slskd_web_password` | slskd web UI password |
| `slskd_api_key` | Optional API key shared by integrations such as Aurral and Stereo; 16 to 255 characters without semicolons. Generate with `openssl rand -hex 32`. Leave unset to disable |

The API key uses role `slskd_api_key_role` (default `ReadWrite`) and is accepted
from `slskd_api_key_cidr` (default any address). Every integration using it gets
the same role and is revoked together. Aurral and Stereo share the Docker
network with slskd and connect to `http://slskd:5030`; the `sl.atelier.house`
route sits behind tinyauth.

### group_vars/social/vault.yml

| Variable | Description |
| --- | --- |
| `mastodon_db_password` | Mastodon PostgreSQL password |
| `mastodon_secret_key_base` | Rails secret key base |
| `mastodon_otp_secret` | OTP secret for 2FA |
| `mastodon_active_record_encryption_deterministic_key` | Persistent Active Record encryption key; preserve across deployments |
| `mastodon_active_record_encryption_key_derivation_salt` | Persistent Active Record key derivation salt; preserve across deployments |
| `mastodon_active_record_encryption_primary_key` | Persistent Active Record primary key; preserve across deployments |
| `mastodon_vapid_private_key` | VAPID private key for push notifications |
| `mastodon_vapid_public_key` | VAPID public key for push notifications |
| `mastodon_aws_access_key_id` | AWS access key for S3 |
| `mastodon_aws_secret_access_key` | AWS secret key for S3 |
### group_vars/tinyauth/vault.yml

| Variable | Description |
| --- | --- |
| `tinyauth_secret` | Session secret |
| `vault_tinyauth_allowed_user` | Primary administrator email |
| `vault_tinyauth_atelier_users` | Comma-separated email list for routes using the shared allowlist |
| `tinyauth_pocketid_client_id` | PocketID OAuth client ID |
| `tinyauth_pocketid_client_secret` | PocketID OAuth client secret |

### group_vars/traefik/vault.yml

| Variable | Description |
| --- | --- |
| `traefik_acme_email` | Email for Let's Encrypt certificates |
| `traefik_cf_dns_api_token` | Cloudflare API token for DNS challenges |

### group_vars/unpackerr/vault.yml

| Variable | Description |
| --- | --- |
| `unpackerr_sonarr_api_key` | Sonarr API key |
| `unpackerr_radarr_api_key` | Radarr API key |
| `unpackerr_lidarr_api_key` | Lidarr API key |

### Minecraft

The [Minecraft role](../roles/minecraft/README.md) preserves RCON passwords from
existing server properties under `no_log`; no replacement password is generated.
The backup role creates a dedicated restricted SSH transfer key on nuc-mini.
Only its public key and max’s verified public host key are Ansible inputs.
Keep the encrypted Borg repository and passphrase unchanged.
