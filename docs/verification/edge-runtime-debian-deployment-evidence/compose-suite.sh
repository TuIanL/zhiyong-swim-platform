set -euxo pipefail
export BUILDKIT_PROGRESS=plain
printf '\n-- online build --\n'
test "$(id -u)" -ne 0
install -d -m 0700 var/es-01/data var/es-01/binding
if [ ! -e var/es-01/compose.env ]; then
    (
        umask 077
        {
            cat deploy/venue/edge-runtime.env.example
            printf 'EDGE_UID=%s\nEDGE_GID=%s\n' "$(id -u)" "$(id -g)"
        } > var/es-01/compose.env
    )
fi

edge_compose() {
    docker compose --project-name zhiyong-edge-es01 \
        --env-file var/es-01/compose.env \
        -f deploy/venue/compose.edge-runtime.yaml "$@"
}

edge_compose config --quiet
edge_compose build edge-runtime
edge_compose --profile setup config --quiet
docker image inspect zhiyong-edge-runtime:es-01 --format 'ES-01 image: {{.Id}} {{.Os}}/{{.Architecture}}'
docker image ls --digests python:3.13.13-slim-trixie
printf '\n-- clean initialization --\n'
edge_compose run --rm --no-deps --pull never -T edge-init python - <<'PY'
import os

from edge_runtime.binding import IsolatedBindingRegistry
from edge_runtime.cli import config

_, scope = config()
IsolatedBindingRegistry(os.environ['EDGE_ISOLATED_BINDING_REGISTRY']).register_fixture(scope)
PY
edge_compose run --rm --no-deps --pull never edge-init
edge_compose up -d --no-build --pull never --wait --wait-timeout 90 edge-runtime

printf '\n-- runtime probes and mounts --\n'
edge_probe() {
    edge_compose exec -T edge-runtime python - "$1" "$2" <<'PY'
import sys
from urllib.error import HTTPError
from urllib.request import urlopen

endpoint, expected = sys.argv[1:]
try:
    response = urlopen('http://127.0.0.1:8765' + endpoint, timeout=2)
except HTTPError as error:
    response = error
with response:
    print(response.status, response.read().decode())
    if response.status != int(expected):
        raise SystemExit(1)
PY
}

edge_probe /healthz 200
edge_probe /readyz 200
edge_probe /diagnostics 200
edge_compose exec -T edge-runtime edge-runtime --help
edge_compose exec -T edge-runtime python - <<'PY_LOCK'
from importlib.metadata import version
from pathlib import Path
import sqlite3
import sys
from packaging.requirements import Requirement

lock = Path("/opt/edge-runtime/requirements-dev.lock")
requirements = [Requirement(line) for line in lock.read_text().splitlines() if line and not line.startswith("#")]
applicable = [item for item in requirements if not item.marker or item.marker.evaluate()]
for item in applicable:
    installed = version(item.name)
    assert item.specifier.contains(installed), (item.name, installed, item.specifier)
print(f"{len(applicable)} image dependencies match lock; Edge={version('zhiyong-edge-runtime')}; Python={sys.version.split()[0]}; SQLite={sqlite3.sqlite_version}")
PY_LOCK
edge_compose exec -T edge-runtime python - <<'PY_MOUNTS'
import os
import stat
from pathlib import Path

data = Path(os.environ["EDGE_DATA_DIR"])
registry = Path(os.environ["EDGE_ISOLATED_BINDING_REGISTRY"])
uid = os.geteuid()
assert uid != 0
assert os.stat(data).st_uid == uid
assert os.stat(registry).st_uid == uid
assert stat.S_IMODE(os.stat(registry).st_mode) == 0o600
assert os.access(data, os.W_OK) and os.access(registry, os.W_OK)
staging = data / "files/staging"
objects = data / "files/objects"
assert os.stat(staging).st_dev == os.stat(objects).st_dev
print(f"runtime uid={uid} gid={os.getegid()}, data={data}, registry={registry}, staging/objects device={os.stat(staging).st_dev}")
PY_MOUNTS
edge_compose run --rm --no-deps --pull never -T edge-init python - <<'PY_INIT_MOUNTS'
import os
assert os.geteuid() != 0
for field in ("EDGE_DATA_DIR", "EDGE_ISOLATED_BINDING_REGISTRY"):
    path = os.environ[field]
    assert os.access(path, os.W_OK)
    assert os.stat(path).st_uid == os.geteuid()
print(f"init uid={os.geteuid()} gid={os.getegid()}, both mounts writable")
PY_INIT_MOUNTS
es_container_id="$(edge_compose ps --quiet edge-runtime)"
docker inspect --format '{{json .Mounts}}' "$es_container_id"
test "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$es_container_id")" = none
printf '\n-- recreate with preserved data --\n'
edge_fixture() {
    edge_compose run --rm --no-deps --pull never -T \
        --volume "$PWD/services/edge-runtime/tests:/tmp/es-01-tests:ro" \
        edge-init python /tmp/es-01-tests/es01_volume_fixture.py "$1"
}

edge_compose stop edge-runtime
edge_fixture seed
edge_fixture snapshot > var/es-01/before.json
before=$(edge_compose ps --all --quiet edge-runtime)
edge_compose up -d --no-build --pull never --wait --wait-timeout 90 --force-recreate edge-runtime
after=$(edge_compose ps --quiet edge-runtime)
printf 'before=%s\nafter=%s\n' "$before" "$after"
test -n "$before" && test -n "$after" && test "$before" != "$after"
edge_probe /readyz 200
edge_fixture snapshot > var/es-01/after.json
cmp var/es-01/before.json var/es-01/after.json

printf '\n-- empty volume and changed identity --\n'
edge_expect_not_ready() {
    if edge_compose up -d --no-build --pull never --wait --wait-timeout 20 --force-recreate edge-runtime; then
        printf '预期未就绪，实际通过了就绪检查\n' >&2
        return 1
    fi
    edge_probe /healthz 200 && edge_probe /readyz 503 && edge_probe /diagnostics 200
}

install -d -m 0700 var/es-01/empty-data
EDGE_DATA_HOST_DIR="$PWD/var/es-01/empty-data" edge_expect_not_ready
test ! -e var/es-01/empty-data/db/edge-runtime.sqlite3

EDGE_NODE_ID=00000000-0000-0000-0000-000000000068 edge_expect_not_ready

edge_compose up -d --no-build --pull never --wait --wait-timeout 90 --force-recreate edge-runtime
edge_fixture snapshot > var/es-01/recovered.json
cmp var/es-01/before.json var/es-01/recovered.json

printf '\n-- offline cold start --\n'
edge_compose stop edge-runtime
es_peer="$(printf '%s\n' "$SSH_CONNECTION" | cut -d ' ' -f 1)"
python3 - "$es_peer" <<'PY_PEER'
import ipaddress
import sys
assert ipaddress.IPv4Address(sys.argv[1]).is_private
PY_PEER
es_nft_table="es01_egress_$$"
es_rollback_unit="es01-egress-rollback-$$"
restore_es01_network() {
    if sudo -n nft list table inet "$es_nft_table" >/dev/null 2>&1; then
        sudo -n nft delete table inet "$es_nft_table" || return 1
    fi
    sudo -n systemctl stop "$es_rollback_unit.timer" 2>/dev/null || true
}
sudo -n systemd-run --quiet --unit="$es_rollback_unit" --on-active=4min /usr/sbin/nft delete table inet "$es_nft_table"
trap restore_es01_network EXIT
sudo -n nft -f - <<NFT_ES01
table inet $es_nft_table {
    chain egress {
        type filter hook output priority 0; policy drop;
        oifname "lo" accept
        ip daddr $es_peer tcp sport 22 accept
        counter drop
    }
    chain forwarded {
        type filter hook forward priority 0; policy drop;
        counter drop
    }
}
NFT_ES01
sudo -n nft list table inet "$es_nft_table"
python3 - <<'PY_NET'
import socket
try:
    with socket.create_connection(("1.1.1.1", 443), timeout=2):
        raise SystemExit("external TCP was unexpectedly reachable")
except OSError as exc:
    print(f"guest public TCP blocked: {type(exc).__name__}")
PY_NET
edge_compose images edge-runtime
edge_compose up -d --no-build --pull never --wait --wait-timeout 90 edge-runtime
edge_probe /healthz 200
edge_probe /readyz 200
edge_fixture snapshot > var/es-01/offline.json
cmp var/es-01/before.json var/es-01/offline.json
es_container_id="$(edge_compose ps --quiet edge-runtime)"
test "$(docker inspect --format '{{.HostConfig.NetworkMode}}' "$es_container_id")" = none
printf 'offline container network_mode: none\n'
sudo -n nft list table inet "$es_nft_table"
restore_es01_network
trap - EXIT
if sudo -n nft list table inet "$es_nft_table" >/dev/null 2>&1; then
    printf 'temporary nftables table was not removed\n' >&2
    exit 1
fi
printf 'temporary guest firewall removed\n'
edge_compose stop edge-runtime
sha256sum var/es-01/{before,after,recovered,offline}.json
