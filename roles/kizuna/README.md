# Kizuna production runbook

The public deployment probes in the API and app pipelines verify that Komodo
finished successfully, the exact commit is live, the SPA deep-link fallback
works, API credentialed CORS is correct, and the private Garage endpoint accepts
the expected upload preflight. The checks below cover the authenticated and
stateful behavior that should not be automated with production credentials.

## iOS OIDC client

Set `vault_kizuna_oidc_public_client_id` in `group_vars/kizuna/vault.yml`
to the iOS public OIDC client ID. The role maps it through
`kizuna_ios_oidc_client_id` to `KIZUNA_IOS_OIDC_CLIENT_ID` in the shared
API and worker environment file. It defaults to an empty string when unset.
The web client continues to use `vault_kizuna_oidc_client_id` and
`vault_kizuna_oidc_client_secret`.

## YouTube enrichment and archival

Add the server-side YouTube Data API v3 key to the Kizuna vault before
deploying:

```yaml
vault_kizuna_youtube_api_key: your-restricted-server-key
```

The role enables video archival by default and shares the resulting settings
with Rails and the Sidekiq containers. `kizuna-worker` consumes only the
default queue; `kizuna-chat-worker` consumes only the chat queue (chat replies,
follow-up suggestions, and chat visuals) at `kizuna_chat_worker_concurrency`;
`kizuna-media-worker` consumes only the media queue at concurrency 1. The media worker uses Deno, yt-dlp with its EJS support package,
and ffmpeg from the Kizuna API image to store an MP4, poster, and selected
captions in the existing Garage bucket. Subtitle selection defaults to
`en.*,en`; override `kizuna_video_archive_sub_langs` in inventory if needed.

For videos that require an authenticated YouTube session, optionally store the
contents of a Netscape-format cookies file in the vault:

```yaml
vault_kizuna_youtube_cookies: |
  # Netscape HTTP Cookie File
  ...
```

The role writes that credential to a mode-`0600` host file and mounts it
read-only into both worker containers. The media worker copies it to an
ephemeral, mode-`0600` path before starting Sidekiq because yt-dlp persists
refreshed cookies when it exits; the host credential remains protected from
container writes. Leave it unset for anonymous yt-dlp access. Never commit the
API key or cookie contents outside the encrypted vault.

After deployment, verify the worker received the non-secret switches and a
non-empty key without printing the credential:

```sh
docker exec kizuna-worker sh -c \
  'test -n "$KIZUNA_YOUTUBE_API_KEY" && test "$KIZUNA_VIDEO_ARCHIVE_ENABLED" = 1'
docker exec kizuna-media-worker sh -c \
  'test -n "$KIZUNA_YOUTUBE_API_KEY" && test "$KIZUNA_VIDEO_ARCHIVE_ENABLED" = 1 && test -w /tmp/kizuna-youtube-cookies.txt && deno --version >/dev/null && yt-dlp --version >/dev/null && python3 -m pip show yt-dlp-ejs >/dev/null'
```

## NAS-backed media storage

Garage continues to provide the private S3 API and presigned playback URLs,
but its large object-block directory is stored under
`Files/Kizuna/Garage` on the NAS. Garage's SQLite metadata stays in the
local `kizuna_kizuna-garage-meta` volume because database metadata should not
live on NFS.

The local-to-NAS migration has completed on `nuc-mini`. Routine deployment
creates the NAS directory and volume, but no longer stops services or copies
the old local data. See [retired migrations](../../docs/retired-migrations.md)
for completion evidence and the archived implementation.

The old local volume is a historical snapshot, not a current rollback copy.
Setting `kizuna_garage_data_nas_enabled: false` selects that local volume;
returning to local storage requires a separate consistent transfer of current
data before redeployment. Retain the old volume until uploads, archived
playback, and a Garage integrity check have all passed:

```sh
docker volume inspect kizuna-garage-data-nas
docker exec kizuna-garage /garage status
docker exec kizuna-garage /garage stats
```

Because the object blocks now live on the NAS, the NUC-local Borg repository
backs up only Garage metadata; it no longer duplicates the unbounded media
library. The `Files/Kizuna/Garage` directory therefore needs to be included
in the NAS's own snapshot or offsite-backup policy.

## Web and image search

Search providers are database rows managed in Kizuna Admin → Agent tools.
Degoog runs on `nuc-mini` and is reachable from the Kizuna API and workers
at `http://degoog:4444` through `proxy-network`; do not use the public URL,
which requires TinyAuth. See the [Degoog runbook](../degoog/README.md).

The role no longer renders `KIZUNA_SEARXNG_*` or runs
`agent_tools:provision`. Routine deployments preserve provider URLs,
priorities, credentials, and enabled states set in Admin. A fresh instance
needs its first provider added in Admin; no provider is seeded from the
homelab environment. Removing the environment variables does not disable
an existing SearXNG database row.

### Cut over from SearXNG

1. Merge and deploy [Kizuna API MR !360](https://git.atelier.house/kizuna/kizuna-api/-/merge_requests/360)
   before relying on Degoog image search. Earlier API images reject image
   searches through Degoog.
2. Deploy this role to remove the legacy SearXNG environment and recurring
   provisioning. In Admin → Agent tools, add or confirm an enabled Degoog
   provider at `http://degoog:4444`, ahead of SearXNG in priority.
3. Verify web and image searches from the API and chat worker. This probe
   prints only result counts, never API keys or image-proxy signatures:

   ```sh
   for container in kizuna-api kizuna-chat-worker; do
     docker exec "$container" bin/rails runner '
       connection = AiToolConnection.where(user_id: nil, kind: "degoog", enabled: true).by_priority.first!
       client = AiToolConnections::DegoogClient.new(connection)
       web = client.search("Balmy Alley murals", limit: 1, record_status: false)
       images = client.search("Balmy Alley murals", images: true, limit: 1, record_status: false)
       abort "web search failed" unless web.ok? && web.results.any?
       abort "image search failed" unless images.ok? && images.results.any? { |entry| entry[:image_url].present? }
       puts "web=#{web.results.length} images=#{images.results.length}"
     '
   done
   ```

4. Disable the instance SearXNG provider in Admin. Ask chat for current
   information and then for pictures; confirm citations and visible images
   with Degoog as the only enabled provider. Redeploy Kizuna and confirm
   SearXNG remains disabled.
5. Before retiring the shared SearXNG container, verify every other consumer
   has switched. Open WebUI defaults to Degoog, but persisted settings can
   override deployment defaults. Check n8n and Vane configuration and saved
   settings too. The [AI retirement procedure](../ai/README.md#retire-the-shared-searxng-service)
   removes the shared service on `max` after Kizuna's provider is disabled.

To disable live search, disable the enabled providers in Admin. After
SearXNG retirement, restoring it as a fallback requires restoring and verifying
the AI service first, then re-enabling its provider in Admin. Keep the disabled
provider row for recovery; do not leave it enabled against a retired endpoint.

## PDF visual understanding

The Kizuna role points PDF OCR at the shared Unlimited-OCR service on `max`.
It also controls the two later stages of visual PDF support independently:

- `kizuna_pdf_visual_enrichment_mode` controls semantic descriptions of page
  images. Supported rollout values are `off`, `report`, and `on`.
- `kizuna_pdf_visual_retrieval_enabled` controls whether chat may inspect a
  rendered source page when the retrieved text is insufficient.

Production enables both settings (`on` and `true`). They are non-secret
settings in `roles/kizuna/defaults/main.yml`; no vault update is required.
Before deploying, configure and enable the PDF visual enrichment task in
Kizuna Admin with a shared image-capable model, and configure an image-capable
chat model for page-image retrieval.

Validate the deployment as follows:

1. Deploy the defaults and verify the API and PDF worker received their
   settings without printing the full environment:

   ```sh
   docker exec kizuna-api sh -c \
     'test "$KIZUNA_PDF_VISUAL_ENRICHMENT_MODE" = on && test "$KIZUNA_PDF_VISUAL_RETRIEVAL_ENABLED" = true'
   docker exec kizuna-pdf-worker sh -c \
     'test -n "$KIZUNA_PDF_OCR_BASE_URL" && test "$KIZUNA_PDF_OCR_MODEL" = unlimited-ocr'
   ```

2. Run a content-free canary against an image-heavy PDF. The known production
   canary is node `019ff533-1897-704a-b3ee-f4d5f29436ed`:

   ```sh
   docker exec kizuna-api env ACTION=ocr_repair NODE_ID=019ff533-1897-704a-b3ee-f4d5f29436ed bin/rails pdfs:visual_backfill
   docker exec kizuna-api env ACTION=ocr_repair NODE_ID=019ff533-1897-704a-b3ee-f4d5f29436ed APPLY=1 bin/rails pdfs:visual_backfill
   docker exec kizuna-api env ACTION=visual NODE_ID=019ff533-1897-704a-b3ee-f4d5f29436ed bin/rails pdfs:visual_backfill
   docker exec kizuna-api env ACTION=visual NODE_ID=019ff533-1897-704a-b3ee-f4d5f29436ed APPLY=1 bin/rails pdfs:visual_backfill
   docker exec kizuna-api env NODE_ID=019ff533-1897-704a-b3ee-f4d5f29436ed PAGE_NUMBERS=5,7,8,9 bin/rails pdfs:visual_probe
   ```

   The commands report opaque IDs, counts, and cursors rather than document
   content. Review the probe result and worker health before continuing.

3. Verify that image-heavy PDFs build useful passages and answer questions
   from their semantic descriptions.
4. Verify chat can inspect an actual page when needed and that the answer cites
   the PDF.

To stop new semantic enrichment, restore the mode to `off`. To disable page
inspection independently, restore retrieval to `false`. Existing OCR text and
semantic descriptions remain available for retrieval after either rollback.

## Chat widgets

`kizuna-widget-compiler` compiles model-written OpenUI Lang into the stored
widget tree for `AiWidgetJob`. It joins only the internal `backend` network,
so it has no egress and no Traefik route. The image is built by kizuna-app CI
as `registry.atelier.house/kizuna/kizuna-app/widget-compiler`; `latest` is
published only from the kizuna-app default branch. It must exist before this
role deploys, because the Compose deployment pulls it and waits for its
health check.

Add the shared secret to the Kizuna vault before deploying. Generate it once
with `openssl rand -hex 32`:

```yaml
vault_kizuna_widget_compiler_secret: generated-hex-value
```

The role renders it as `WIDGET_COMPILER_SECRET` in both
`env/widget-compiler.env` and the shared API and worker environment file,
together with `WIDGET_COMPILER_URL=http://kizuna-widget-compiler:4100`. A
blank URL in the API disables widgets; a blank secret disables the sidecar's
header check.

After deployment, verify the container is healthy, the API received both
settings, and the API can reach the sidecar, without printing the secret:

```sh
docker inspect --format '{{.State.Health.Status}}' kizuna-widget-compiler
docker exec kizuna-api sh -c \
  'test -n "$WIDGET_COMPILER_URL" && test -n "$WIDGET_COMPILER_SECRET"'
docker exec kizuna-worker sh -c \
  'test -n "$WIDGET_COMPILER_URL" && test -n "$WIDGET_COMPILER_SECRET"'
docker exec kizuna-api curl --fail --silent http://kizuna-widget-compiler:4100/health
```

To disable widgets without removing the sidecar, blank
`WIDGET_COMPILER_URL` in `templates/env/api.env.j2` and redeploy.

## AI run recovery

`ReconcileAiRunsJob` runs every minute on the default queue
(`kizuna-worker`). It recovers chat runs whose worker
died, which happens on every deploy because the workers restart: lost
enqueues, expired leases, missed deadlines, and pending cancellations.
`kizuna_ai_run_reconciler_mode` renders as `KIZUNA_AI_RUN_RECONCILER_MODE`
in the shared API and worker environment file and defaults to `enforce`.

`report` logs and instruments the decisions the reconciler would make without
changing any run. Use it as the kill switch: set
`kizuna_ai_run_reconciler_mode: report` in inventory and redeploy. Switching
to `report` needs no rollback, and `enforce` can be restored the same way. The
API rejects any other value.

After deployment, verify the worker received the mode:

```sh
docker exec kizuna-worker sh -c 'echo "reconciler mode: ${KIZUNA_AI_RUN_RECONCILER_MODE:-MISSING}"'
```

Expect `reconciler mode: enforce`. A bare `test` prints nothing whether it
passes or fails, so it cannot confirm the setting.

## Web Push

Browser push for Tasks, Reminders, and Memory questions is signed with a
VAPID P-256 key pair. Store both halves in the Kizuna vault in the base64url
form produced by the `web-push` gem (`WebPush.generate_key`):

```yaml
vault_kizuna_vapid_public_key: "base64url-uncompressed-public-point"
vault_kizuna_vapid_private_key: "base64url-private-scalar"
```

The role renders them as `VAPID_PUBLIC_KEY` and `VAPID_PRIVATE_KEY` in the
shared API and worker environment file, together with `VAPID_SUBJECT` from
`kizuna_vapid_subject` (default `mailto:info@kizuna.fm`). Blank keys
disable push; the authenticated `/push/vapid_public_key` endpoint then
returns `service_unavailable`.

Generate the pair once and keep it. Browsers bind each subscription to the
public key, so rotating the pair invalidates every existing subscription
until each device subscribes again.

After deployment, verify the API and workers received the pair without
printing it:

```sh
for container in kizuna-api kizuna-worker; do
  docker exec "$container" sh -c 'for v in VAPID_PUBLIC_KEY VAPID_PRIVATE_KEY VAPID_SUBJECT; do
    eval "val=\$$v"; [ -n "$val" ] && echo "'"$container"' $v: set" || echo "'"$container"' $v: MISSING"; done'
done
```

Expect six lines ending in `set`. Only whether each variable is set is
printed, never its value.

## Shared geo services

PlaceMap address lookup uses the shared [Photon](../photon/README.md) stack;
walking routes use [Valhalla](../valhalla/README.md). Deploy both before Kizuna.
They have independent Compose projects and Komodo Stack resources.

Their URLs are set in Kizuna's Admin -> Agent tools -> Geo services, not by this
role. Enter the values of `photon_url` and `valhalla_url` from
[group_vars/compute_servers/common.yml](../../group_vars/compute_servers/common.yml).
They do not follow the inventory: when a service moves to another host, change
its URL in Admin. An unset or disabled service turns off its feature: places
render without map pins, or routes use straight-line estimates. The API and
workers read the settings from the database on each request and reach the
services through `proxy-network`, which permits egress.

Photon shares the worldwide `dawarich-photon-data`
volume with Dawarich's client; Valhalla retains its US/Japan routing data at
`/srv/kizuna-router`. See the [Photon runbook](../photon/README.md) for the
consolidation procedure and data refresh requirements.

## First acceptance pass

1. Deploy this role and the backup role, then merge one API or app change so its
   default-branch pipeline exercises the Komodo completion and revision gates.
2. Confirm `docker compose ps` reports the API, Postgres, Redis,
   screenshotter, and widget compiler as healthy. Verify the shared Photon
   and Valhalla stacks separately, then query both from the API. Confirm
   the workers are running.
3. Sign in through PocketID. Sign out and back in with the password path as a
   second check when password login is enabled.
4. Create and edit a two-line note, reload it, and confirm autosave preserved
   the content. Turn a note into a task; exercise date, time, and priority.
5. Capture a generic link, an image, and a public YouTube URL. Confirm the link
   preview completes, the image survives a reload, and the video receives its
   title, channel, duration, and poster. Confirm the worker eventually marks
   its local copy ready and playback prefers the archived media.
6. Start a chat that uses a source. Confirm streaming, cancel/reload behavior,
   the collapsible Thinking section, and the inline Sources pill. Open Run
   details from the overflow menu.
7. Create and remove a connection between two nodes and verify both node detail
   views agree.
8. Repeat the capture/edit/task path once from a narrow mobile viewport.

Record friction as product issues; do not broaden this rollout PR with fixes
found during the pass.

## Reaper audit

`KIZUNA_REAPER_DRY_RUN` intentionally starts at `1`. Run the job once after the
stack has accumulated representative uploads:

```sh
docker exec kizuna-worker bin/rails runner 'PruneUnclaimedUploadsJob.perform_now' 2>&1
docker logs --since 24h kizuna-worker 2>&1 | grep '\[reaper\]'
```

For every `DRY_RUN_WOULD_DELETE` line, verify the ledger row is unclaimed and
older than the grace period, and that its object key is not referenced by a
node, avatar, or retained chat attachment. A zero-candidate run is useful but
is not sufficient evidence to enable deletion. Change the default to `"0"`
only in a dedicated follow-up after at least one representative candidate has
been reviewed.

## Backup and restore drill

After deploying the backup role, trigger a backup and confirm it contains both
the Kizuna PostgreSQL dump and Garage volumes:

```sh
docker exec borgmatic borgmatic --verbosity 1
docker exec borgmatic borgmatic list --archive latest --find '*kizuna*'
```

Restore the database into an isolated PostgreSQL container on
`backend-internal`; never restore over the live Kizuna database for a drill:

```sh
KIZUNA_DRILL_PASSWORD="$(openssl rand -hex 24)"
docker run -d --rm --name kizuna-restore-drill --network backend-internal \
  -e POSTGRES_DB=kizuna_api_production \
  -e POSTGRES_USER=kizuna \
  -e POSTGRES_PASSWORD="$KIZUNA_DRILL_PASSWORD" \
  pgvector/pgvector:pg16
until docker exec kizuna-restore-drill pg_isready -U kizuna \
  -d kizuna_api_production; do sleep 1; done
docker exec borgmatic borgmatic restore --archive latest \
  --database kizuna_api_production \
  --hostname kizuna-restore-drill \
  --username kizuna \
  --password "$KIZUNA_DRILL_PASSWORD"
docker exec kizuna-restore-drill psql -U kizuna -d kizuna_api_production \
  -c 'select count(*) from nodes;'
docker stop kizuna-restore-drill
unset KIZUNA_DRILL_PASSWORD
```

For Garage, extract the latest archive to scratch storage and confirm it
contains the object-data tree plus a recent file under the metadata volume's
`snapshots/` directory. Perform the full Garage recovery in an isolated Compose
project with new volume names and no public Traefik labels, then retrieve a
known captured image through that isolated S3 endpoint. Do not attach restored
volumes to the live stack during a drill.

The deployment is ready for trusted daily use only after both isolated restore
checks pass.
