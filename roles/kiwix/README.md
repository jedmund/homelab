# Kiwix

Offline Wikipedia and other ZIM archives on `ryzen`, managed as the `kiwix`
Compose project in `/opt/docker/kiwix`. kiwix-serve reads `/srv/kiwix`
read-only and publishes `kiwix_host_port` (8090).

| Client | URL | Authentication |
| --- | --- | --- |
| Browser | `https://wiki.atelier.house` | TinyAuth, any PocketID account |
| LAN services | `kiwix_url` from [group_vars](../../group_vars/compute_servers/common.yml) | None |

The published port bypasses UFW, so any LAN client can reach it. The archives
are public data. Nothing on `ryzen` is backed up; download them again instead.

## First deployment

1. Deploy the role. It stages the fetch script and skips the container
   because the ZIM file is missing:

   ```sh
   make -C deploy kiwix
   ```

2. On `ryzen`, download the archive. The August 2026 English Wikipedia with
   images is 127 GB. The script resumes when re-run and verifies the SHA-256:

   ```sh
   tmux new -s kiwix '/opt/docker/kiwix/fetch_zims.sh'
   ```

3. Deploy the role again.
4. Deploy `ddclient`, `tinyauth`, `traefik`, and `gatus`, in that order. TinyAuth
   must know the hostname before Traefik routes to it.
5. Add a UniFi LAN DNS record for `wiki.atelier.house` pointing to the gateway,
   `192.168.1.6`.

## Verification

```sh
curl -s http://192.168.1.9:8090/catalog/v2/entries
curl -s 'http://192.168.1.9:8090/search?books.name=wikipedia_en_all_maxi&pattern=ocean'
curl -sI https://wiki.atelier.house/
```

Expect one catalog entry per ZIM file, search results, and `401` from TinyAuth
without a session. The Gatus check sees only that `401`, so it does not detect a
stopped Kiwix container.

## Add or update an archive

Choose a file from <https://download.kiwix.org/zim/> and read `<url>.sha256`.
Edit `kiwix_zims`, deploy to stage the new fetch script, run the script, and
deploy again. The running container is unchanged until the second deployment.
Then delete the old file from `/srv/kiwix`. Check `df -h /` first: an update
holds both copies. Upstream removes old builds, so a pinned URL can expire.
