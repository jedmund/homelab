# Overpass

Query API for OpenStreetMap features in the US and Japan, managed on `ryzen` as
the `overpass` Compose project in `/opt/docker/overpass`. It publishes
`overpass_host_port` (8091) on the LAN. There is no Traefik route, public
hostname, or authentication, and the published port bypasses UFW. Clients use
`overpass_url` from
[group_vars](../../group_vars/compute_servers/common.yml) and send queries to
`/api/interpreter`.

The database has no object metadata (user, changeset) and no areas, so
`area[...]` queries return nothing. Search with `around`, a bounding box, or an
object ID. `overpass_space` limits the memory of all running queries together.

The container needs write access to `/srv/overpass` for its dispatcher sockets
and shared files. There is no update feed: the image follows one feed, and the
two regions have separate ones. [Geo refresh](../geo_refresh/README.md) rebuilds it twice a month
once its timer is enabled; the manual steps below are the fallback. Nothing on
`ryzen` is backed up (see [Backup](../backup/README.md)).

## Build or refresh the database

[`files/overpass_build.sh`](files/overpass_build.sh) downloads the Geofabrik
extracts if `pbf/` does not have them, merges them, and streams the result into
`update_database`. Messages such as `Way ... used in relation ... not found` are
expected for extracts. On 2026-12-02 a full build on max took 2 h 14 min, while
a Valhalla build ran for part of that time, and produced 51 GB.

1. On max, copy the script into a new scratch directory and run it under `tmux`
   with the image from `overpass_image`:

   ```sh
   IMG='wiktorn/overpass-api:v0.7.62.11@sha256:c94f965a02f835abbe574109ff1a58498e5c96254a349e36ed4819467d10e027'
   mkdir ~/overpass-build && cd ~/overpass-build
   # copy roles/overpass/files/overpass_build.sh here
   ./overpass_build.sh "$PWD" "$IMG" 2>&1 | tee build.log
   ```

2. From a workstation that can reach both hosts, copy the database to staging:

   ```sh
   ssh -p 6768 justin@192.168.1.100 'tar -C ~/overpass-build/out -cf - .' \
     | ssh justin@192.168.1.9 \
       'sudo mkdir -p /srv/overpass-staging &&
        sudo tar -C /srv/overpass-staging -xf - &&
        sudo chown -R 1000:1000 /srv/overpass-staging'
   ```

3. On ryzen, swap it in. For the first deployment, skip the `docker compose`
   commands and remove the empty `/srv/overpass` with `rmdir` instead of the
   first `mv`, then run `make -C deploy overpass`:

   ```sh
   cd /opt/docker/overpass && docker compose down
   sudo mv /srv/overpass /srv/overpass-old
   sudo mv /srv/overpass-staging /srv/overpass
   docker compose up -d --wait
   ```

4. Run the checks below, then delete `/srv/overpass-old` and the scratch
   directory on max.

## Verification

```sh
U=http://192.168.1.9:8091/api/interpreter
# Cafes near Shimokitazawa, then toilets and drinking water in Dolores Park.
curl -s $U --data-urlencode 'data=[out:json][timeout:5];nwr(around:800,35.66,139.67)[amenity=cafe];out tags center 5;'
curl -s $U --data-urlencode 'data=[out:json][timeout:5];nwr(around:400,37.7596,-122.4269)[amenity~"^(toilets|drinking_water)$"];out tags center;'
```

Each must return elements. `osm3s.timestamp_osm_base` is the age of the data.
