#!/usr/bin/env bash
# Build the shared Valhalla tiles from Geofabrik extracts.
# Run it on max (see roles/valhalla/README.md), not on the serving host.
#
#   router_build.sh <scratch-dir> <valhalla-image>
#
# valhalla_build_tiles reads each PBF several times, so the extracts are
# downloaded to <scratch-dir>/pbf rather than streamed, and deleted with the
# intermediate tile directory once the build succeeds. The result is
# <scratch-dir>/out/{valhalla_tiles.tar,admins.sqlite,timezones.sqlite},
# owned by the invoking user.
#
# Elevation tiles are kept in <scratch-dir>/elevation, or in $ELEVATION_DIR, so
# a later build can reuse them. They are build inputs only: grades are written
# into the routing tiles, and the serving host does not need them.
set -euo pipefail

if [ $# -ne 2 ]; then
  echo "usage: $0 <scratch-dir> <valhalla-image>" >&2
  exit 64
fi

SCRATCH=$1
IMAGE=$2
EXTRACTS=${EXTRACTS:-"north-america/us asia/japan"}
THREADS=${THREADS:-32}
ELEVATION_DIR=${ELEVATION_DIR:-"$SCRATCH/elevation"}
# An uncompressed one-arc-second tile: 3601 x 3601 samples of two bytes.
ELEVATION_TILE_BYTES=25934402

cd "$SCRATCH"
mkdir -p pbf work out "$ELEVATION_DIR"
if [ -n "$(ls -A out)" ]; then
  echo "$SCRATCH/out is not empty; remove it first" >&2
  exit 1
fi

pbfs=()
for extract in $EXTRACTS; do
  file="pbf/$(basename "$extract")-latest.osm.pbf"
  if [ ! -s "$file" ]; then
    curl -sSfL -o "$file.part" "https://download.geofabrik.de/$extract-latest.osm.pbf"
    curl -sSfL -o "$file.md5" "https://download.geofabrik.de/$extract-latest.osm.pbf.md5"
    (cd pbf && sed "s/ .*-latest.osm.pbf/  $(basename "$file").part/" "$(basename "$file").md5" | md5sum -c --quiet)
    mv "$file.part" "$file"
  fi
  pbfs+=("/data/$file")
done

valhalla() {
  docker run --rm --init --name valhalla-build \
    --cpu-shares "${CPU_SHARES:-1024}" --user "$(id -u):$(id -g)" -v "$SCRATCH:/data" \
    -v "$ELEVATION_DIR:/elevation" -w /data "$IMAGE" "$@"
}

valhalla valhalla_build_config \
  --mjolnir-tile-dir /data/work/tiles \
  --mjolnir-tile-extract /data/out/valhalla_tiles.tar \
  --mjolnir-admin /data/out/admins.sqlite \
  --mjolnir-timezone /data/out/timezones.sqlite \
  --additional-data-elevation /elevation \
  --mjolnir-concurrency "$THREADS" >work/valhalla.json

stage() {
  echo "$(date -u +%FT%TZ) $1"
}

stage timezones
# The script downloads timezone polygons and unpacks them into its working
# directory.
valhalla bash -c 'cd /data/work && valhalla_build_timezones > /data/out/timezones.sqlite'
stage admins
valhalla valhalla_build_admins -c /data/work/valhalla.json "${pbfs[@]}"
stage tiles
# Stop before the elevation stage: the downloader reads the graph to decide
# which elevation tiles are needed.
valhalla valhalla_build_tiles -c /data/work/valhalla.json -j "$THREADS" \
  -e restrictions "${pbfs[@]}"
stage elevation-download
# Tiles already present are skipped, so remove any truncated by an earlier run.
find "$ELEVATION_DIR" -name '*.hgt' ! -size "${ELEVATION_TILE_BYTES}c" -delete
valhalla valhalla_build_elevation -c /data/work/valhalla.json --from-tiles \
  --decompress -p 16 -v 2>&1 | tee work/elevation.log
# The downloader exits 0 when tiles fail, which would leave flat areas.
if grep -qE "couldn't be downloaded|was corrupted" work/elevation.log ||
  [ -z "$(find "$ELEVATION_DIR" -name '*.hgt' -print -quit)" ] ||
  [ -n "$(find "$ELEVATION_DIR" -name '*.hgt' ! -size "${ELEVATION_TILE_BYTES}c" -print -quit)" ]; then
  echo "elevation download incomplete; empty $SCRATCH/out and re-run" >&2
  exit 1
fi
stage elevation
valhalla valhalla_build_tiles -c /data/work/valhalla.json -j "$THREADS" \
  -s elevation "${pbfs[@]}"
stage extract
valhalla valhalla_build_extract -c /data/work/valhalla.json -v
stage finished

rm -rf work pbf
du -sh out/*
