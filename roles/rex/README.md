# rex

Installs the [Rex](https://pkgs.superlogical.com/rex) server on every Linux
host in the `rex` inventory group and starts a personal server for the host's
`ansible_user`, so Rex clients reach each host over SSH. `mac-mini` is not in
the group; Rex for Mac runs its own server.

| OS family | Source | Updates |
| --- | --- | --- |
| Debian (Ubuntu) | `rex` from the Rex apt repository, pinned above the distribution's unrelated `rex` package | Each deploy installs the newest package on `rex_channel` (`rex_apt_state: latest`) |
| Archlinux (CachyOS) | `rex` from the Rex pacman repository | First install only; later updates arrive with routine `pacman -Syu` |

`rex_channel` defaults to `snapshot`, a frequent and possibly unstable build.
Rex on Linux is in testing. To change channels, set `rex_channel` to `preview`
or `stable` and redeploy; returning to `snapshot` is a downgrade, which the
apt task allows.

On Arch, installing a package from a refreshed database requires a full
system upgrade, because pacman does not support partial upgrades. The first
deploy to an Arch host therefore runs `pacman -Syu rex`. Later deploys leave
the package alone.

## Personal server

The role runs `rex server install` as `ansible_user`, without sudo. It enables
the packaged `rex.socket` systemd user unit, which starts the server on the
first connection, and turns on lingering for the account so the server starts
at boot and keeps running while the user is logged out. The task is skipped
when the socket is already enabled and lingering is on. Set
`rex_server_install: false` to install only the package.

## Deploy and verify

```sh
make deploy-rex
```

`gaming-pc` is often off and reports as unreachable; rerun later with
`make deploy-limit HOST=gaming-pc PLAYBOOK=deploy/rex.yml`.

From a client:

```sh
ssh <host> rex version
rex -S ssh://<user>@<host> ls
```

On the host, `rex server status` shows the listener and version, and
`systemctl --user is-enabled rex.socket` reports `enabled`.
