#!/usr/bin/env bash
# Build the Overpass database from Geofabrik extracts.
# Run it on max (see roles/overpass/README.md), not on the serving host.
#
#   overpass_build.sh <scratch-dir> <overpass-image>
#
# The extracts are read from <scratch-dir>/pbf and downloaded there if missing.
# They are merged and streamed into update_database, which avoids the bz2 round
# trip of the image's own init mode. The result is <scratch-dir>/out, the
# container's /db directory, owned by the invoking user.
set -euo pipefail

if [ $# -ne 2 ]; then
  echo "usage: $0 <scratch-dir> <overpass-image>" >&2
  exit 64
fi

SCRATCH=$1
IMAGE=$2
EXTRACTS=${EXTRACTS:-"north-america/us asia/japan"}

cd "$SCRATCH"
mkdir -p pbf out
if [ -n "$(ls -A out)" ]; then
  echo "$SCRATCH/out is not empty; remove it first" >&2
  exit 1
fi

stage() {
  echo "$(date -u +%FT%TZ) $1"
}

stage download
pbfs=()
for extract in $EXTRACTS; do
  file="pbf/$(basename "$extract")-latest.osm.pbf"
  if [ ! -s "$file" ]; then
    curl -sSfL -o "$file.part" "https://download.geofabrik.de/$extract-latest.osm.pbf"
    curl -sSfL -o "$file.md5" "https://download.geofabrik.de/$extract-latest.osm.pbf.md5"
    (cd pbf && sed "s/ .*-latest.osm.pbf/  $(basename "$file").part/" "$(basename "$file").md5" | md5sum -c --quiet)
    mv "$file.part" "$file"
  fi
  pbfs+=("/scratch/$file")
done

overpass() {
  docker run --rm --init --name overpass-build \
    --cpu-shares "${CPU_SHARES:-1024}" --user "$(id -u):$(id -g)" --entrypoint bash \
    -v "$SCRATCH:/scratch" "$IMAGE" -euo pipefail -c "$@"
}

# The database is as old as its oldest extract.
# shellcheck disable=SC2016 # expanded inside the container
VERSION=$(overpass 'for f in "$@"; do
    osmium fileinfo -g header.option.osmosis_replication_timestamp "$f"
  done | sort | head -n 1' bash "${pbfs[@]}")
if [[ ! $VERSION =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}T ]]; then
  echo "no replication timestamp in the extracts" >&2
  exit 1
fi

stage "import $VERSION"
# shellcheck disable=SC2016 # expanded inside the container
overpass 'version=$1; shift
  mkdir -p /scratch/out/db
  osmium merge --no-progress -f osm -o - "$@" |
    /app/bin/update_database --db-dir=/scratch/out/db/ --version="$version" \
      --compression-method=lz4 --map-compression-method=lz4 --flush-size=16
  cp -r /app/etc/rules /scratch/out/db/' bash "$VERSION" "${pbfs[@]}"

# The entrypoint starts serving, rather than initializing, when this exists.
touch out/init_done
stage finished
du -sh out
