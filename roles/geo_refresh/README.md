# Geo refresh

Rebuilds the [Overpass](../overpass/README.md) and
[Valhalla](../valhalla/README.md) data from current Geofabrik extracts on `max`
and publishes it to `ryzen`. `geo-refresh.timer` runs on the 1st and 15th at
01:00 host time. Photon, Protomaps, and Kiwix are not covered.

## How a run works

`/usr/local/sbin/geo-refresh` on max:

1. Downloads the US and Japan extracts once and builds Overpass, then Valhalla,
   with the serving roles' own build scripts and pinned images.
2. Serves each result on a loopback port and runs `geo-check`.
3. Sends the result with a checksum manifest to ryzen over SSH.

`/usr/local/sbin/geo-receive` on ryzen:

1. Extracts into `<data>-staging` as the `geo-refresh` user and verifies every
   checksum. The service keeps running.
2. Stops the service, renames the directories, and starts it.
3. Runs `geo-check` and requires a newer data timestamp than before. Otherwise it
   restores the old data.
4. Keeps the old data in `<data>-previous` until the next swap.

The Overpass timestamp is the age of the OpenStreetMap data. Valhalla reports only
when its tiles were built, so a stale Geofabrik mirror shows up as an Overpass
failure. The two services are handled separately, and either failure makes the
run fail and pings Healthchecks.

Builds reuse only the elevation tiles in `/var/lib/geo-refresh/elevation`, which
are downloaded on the first run. Containers run with a reduced CPU weight because
systemd limits do not apply to them.

## Access

max holds a dedicated SSH key in `/etc/geo-refresh`, generated there by Ansible.
On ryzen it belongs to the `geo-refresh` user, works only from max's address, and
can run only `sudo geo-receive`. ryzen's host key is pinned. To replace the key,
delete `/etc/geo-refresh/id_ed25519*` on max and deploy again.

## Deployment

Deploy Overpass and Valhalla on ryzen first.

```sh
make -C deploy geo_refresh
```

The timer stays off until `geo_refresh_timer_enabled` is true, which needs
`geo_refresh_healthchecks_url` (see [secrets](../../docs/secrets.md)). Before
enabling it, do one supervised run on max and read its log:

```sh
sudo systemctl start --no-block geo-refresh.service
journalctl -fu geo-refresh.service
```

Image pins are copied at deployment, so deploy this role after changing the
Overpass or Valhalla image.

## Failures

```sh
journalctl -u geo-refresh.service   # on max
journalctl -t geo-receive           # on ryzen
```

A failed run leaves the previous data serving. `ROLLBACK FAILED` means the service
is down or wrong: the rejected data is in `<data>-failed`. To go back by hand on
ryzen, for example for Overpass:

```sh
cd /opt/docker/overpass && docker compose stop
sudo mv /srv/overpass /srv/overpass-failed
sudo mv /srv/overpass-previous /srv/overpass
docker compose up -d --wait
```
