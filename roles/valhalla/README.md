# Valhalla

Shared internal service on `ryzen`, managed as the `valhalla` Compose project
in `/opt/docker/valhalla`. It publishes `valhalla_host_port` (8002) on the host's
LAN address; there is no Traefik route or public hostname. The URL is
`valhalla_url` in
[group_vars/compute_servers/common.yml](../../group_vars/compute_servers/common.yml),
which follows the `valhalla` inventory group. Kizuna on `nuc-mini` keeps it in
its Admin settings (Agent tools, Geo services); change it there when Valhalla
moves. The published port bypasses UFW,
so any LAN client can reach it.

## Deployment

The container keeps the `kizuna-router` alias on `backend-internal` for clients
on the same host. The image, US/Japan tiles, runtime user,
thread count, and cache limit are preserved from the Kizuna deployment.

Deploy from the repository root after preparing all three dataset files:

```sh
make -C deploy valhalla
```

The role checks for the tile archive, admin database, and timezone database
before deploying. It refuses to start while the old `kizuna-router` container
exists. For a legacy deployment, first remove only `kizuna-router` from
Kizuna's Compose file, then stop and remove that old container. Preserve
`/srv/kizuna-router` and its ownership when deploying this role. Keep the data
mount read-only and verify actual routes as well as health.

## Tiles and serving

`valhalla` runs [Valhalla](https://github.com/valhalla/valhalla) to give
route PlaceMaps walking paths with per-leg distance and time. The API calls
`POST /route` with `costing: pedestrian`, one attempt with a 5 s timeout. With
the service unset or disabled in Admin, legs fall back to straight-line estimates. The service joins only the
internal `backend` network, so it has no egress and no Traefik route.

The image is the official `ghcr.io/valhalla/valhalla`, pinned by tag and
digest in [defaults](defaults/main.yml). It has no image user, so Compose
runs it as the shared runtime user (`puid`/`pgid`). On every start, the
container generates its configuration with the image's
`valhalla_build_config`, so the configuration matches the Valhalla version,
then serves `valhalla_tiles.tar` from `/srv/kizuna-router`, mounted read-only.
Nothing on `ryzen` is backed up (see [Backup](../backup/README.md)); the
directory is rebuilt from the upstream extracts. The role stops before deploying if the
tile archive is missing.

Valhalla was chosen over GraphHopper and OSRM because it reads the tile
archive through `mmap` with a bounded cache (`valhalla_cache_bytes`).
GraphHopper and OSRM load the whole routing graph into process memory, which
for the United States does not fit next to the rest of nuc-mini.

Measured on 2026-10-16 with Geofabrik extracts of that day: the build on max
took 31 minutes and needed 14.8 GB of extracts plus at least 90 GB of
intermediate tiles. The result is 23 GiB (`valhalla_tiles.tar`, 18,677 tiles)
plus 141 MB of admin and timezone databases. On nuc-mini, Valhalla answered
`/status` within a second of starting with a resident size of about 215 MiB.
A four-leg 3.3 km loop and a two-leg 2.7 km route took 20–70 ms, including
with eight requests at once.

`router_build.sh` adds elevation, and tiles with it have been live since
2026-12-02. That build took about 36 minutes on max, of which the elevation
download was 4 and the grades 3. It used 35 GB of elevation tiles (1,420) and
produced a 25.2 GB tile archive. The grades are stored in the routing tiles, so
ryzen does not need the elevation files.

Elevation also changes which path is chosen. Pedestrian costing defaults to
`use_hills: 0.5`, which can take a longer path to avoid a climb. A test build of
Hawaii on 2026-12-02 gave these results for one steep Honolulu route:

| Tiles | `use_hills` | Uphill | Downhill |
| --- | --- | --- | --- |
| 2026-10-16, no elevation | default | 2.43 km, 1729 s | 2.43 km, 1729 s |
| Elevation | default (0.5) | 3.12 km, 3522 s | 2.63 km, 2077 s |
| Elevation | 1 | 2.43 km, 3059 s | not tested |

A flat Waikiki route was identical with both sets of tiles. Clients that prefer
the direct path can send `costing_options.pedestrian.use_hills: 1`.

### Build or refresh the tiles

[Geo refresh](../geo_refresh/README.md) does this twice a month once its timer is
enabled. By hand, build the tiles on max, then copy them to ryzen, for example after a Valhalla upgrade that changes the tile format
(read the release notes).

[`files/router_build.sh`](files/router_build.sh) runs the build. It downloads
`us-latest.osm.pbf` and `japan-latest.osm.pbf` from Geofabrik and checks
their MD5 sums. `valhalla_build_tiles` reads each extract several times, so
they are stored in the scratch directory rather than streamed. It then builds
the timezone and admin databases and the graph, downloads the elevation tiles
the graph covers, adds grades, writes the tile archive, and deletes the extracts
and intermediate tiles. Elevation tiles are 26 MB each and stay in `elevation/`
(or `$ELEVATION_DIR`) for reuse. The build stops if any elevation tile is missing
or truncated; empty `out/` and run it again, and complete tiles are kept. Valhalla warns that building
from more than one extract is discouraged; that concerns overlapping
extracts with duplicate OSM IDs, and these two do not overlap. The admin
`NOT NULL constraint failed` errors are expected for a non-planet build.

1. On max, copy the script into a new scratch directory with at least 120 GB
   free, plus 35 GB for the elevation tiles, and run it under `tmux` or `nohup` with the image from
   `valhalla_image`:

   ```sh
   IMG='ghcr.io/valhalla/valhalla:3.9.1@sha256:4fd114eb1d26b8fc2f43bcb3df234c1b63a0bf13c277405e5943d5361dc575de'
   mkdir ~/valhalla-build && cd ~/valhalla-build
   # copy roles/valhalla/files/router_build.sh here
   ./router_build.sh "$PWD" "$IMG" 2>&1 | tee build.log
   ```

2. Check the result on max before copying:

   ```sh
   docker run -d --rm --name valhalla-check --user "$(id -u):$(id -g)" \
     -p 127.0.0.1:8099:8002 -v "$PWD/out:/data:ro" "$IMG" bash -ec '
       valhalla_build_config --mjolnir-tile-extract /data/valhalla_tiles.tar \
         --mjolnir-admin /data/admins.sqlite \
         --mjolnir-timezone /data/timezones.sqlite \
         --httpd-service-listen tcp://0.0.0.0:8002 > /tmp/valhalla.json
       exec valhalla_service /tmp/valhalla.json 4'
   curl -s http://127.0.0.1:8099/status
   curl -s http://127.0.0.1:8099/route -H 'Content-Type: application/json' -d '
     {"locations": [{"lat": 37.7793, "lon": -122.4193},
                    {"lat": 37.7955, "lon": -122.3937}],
      "costing": "pedestrian", "directions_type": "none"}'
   curl -s http://127.0.0.1:8099/route -H 'Content-Type: application/json' -d '
     {"locations": [{"lat": 35.6596, "lon": 139.6987},
                    {"lat": 35.6717, "lon": 139.7032}],
      "costing": "pedestrian", "directions_type": "none"}'
   # Steep Honolulu route, up then down. Equal times mean elevation is missing.
   for body in \
     '{"locations":[{"lat":21.2843,"lon":-157.7985},{"lat":21.2990,"lon":-157.7850}],"costing":"pedestrian","directions_type":"none"}' \
     '{"locations":[{"lat":21.2990,"lon":-157.7850},{"lat":21.2843,"lon":-157.7985}],"costing":"pedestrian","directions_type":"none"}'; do
     curl -s http://127.0.0.1:8099/route -H 'Content-Type: application/json' -d "$body"
   done
   docker stop valhalla-check
   ```

3. From a workstation that can reach both hosts, copy the files to a staging
   directory on ryzen and give them to the runtime user:

   ```sh
   ssh -p 6768 justin@192.168.1.100 \
       'tar -C ~/valhalla-build/out -cf - \
          valhalla_tiles.tar admins.sqlite timezones.sqlite' \
     | ssh justin@192.168.1.9 \
       'sudo mkdir -p /srv/kizuna-router/staging &&
        sudo tar -C /srv/kizuna-router/staging -xf - &&
        sudo chown -R 977:988 /srv/kizuna-router/staging'
   ```

   On ryzen, swap the files into place. The router is stopped only for
   the rename:

   ```sh
   cd /opt/docker/valhalla && docker compose stop valhalla
   cd /srv/kizuna-router
   for f in valhalla_tiles.tar admins.sqlite timezones.sqlite; do
     sudo mv "staging/$f" "$f"
   done
   sudo rmdir staging
   cd /opt/docker/valhalla && docker compose start valhalla
   ```

   For the first build, extract straight into `/srv/kizuna-router` and skip
   the swap.

4. Run the checks below and compare a steep route in both directions: the
   uphill time must be longer. Then delete `~/valhalla-build` on max, keeping
   `elevation/` if another build is planned.

### Verify the router

On ryzen:

```sh
docker inspect --format '{{.State.Health.Status}}' valhalla
```

On nuc-mini:

```sh
ROUTER=$(docker exec kizuna-api bin/rails runner 'puts GeoService.url_for("router")')
docker exec kizuna-api curl --fail --silent "$ROUTER/status"
```
