# Venue 部署 Profile

Mike 维护。场馆部署仅包含 [Edge Runtime](../../services/edge-runtime/README.md) 和 [Venue Console](../../apps/venue-console/README.md)，覆盖场馆 LAN、本地存储和现场运维。部署配置随可运行切片补充。

## ES-01 Debian 隔离部署

[Compose 配置](compose.edge-runtime.yaml)面向 Debian 13 amd64 CPU 验证，使用 SQLite、合成身份与 Mock Cloud。Runtime 在容器内监听回环地址，通过 `compose exec` 检查。测试环境需要能运行 Linux 容器的 Docker Engine 与 Compose。以下命令在干净检出的仓库根目录由非 root 操作者执行。

### 构建与首次初始化

```bash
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
```

首次安装时，向独立的绑定目录登记一次合成身份。登记库只接受一次创建，已有安装在后续启动和重建中继续复用原登记库与数据目录。

```bash
edge_compose run --rm --no-deps --pull never -T edge-init python - <<'PY'
import os

from edge_runtime.binding import IsolatedBindingRegistry
from edge_runtime.cli import config

_, scope = config()
IsolatedBindingRegistry(os.environ['EDGE_ISOLATED_BINDING_REGISTRY']).register_fixture(scope)
PY
edge_compose run --rm --no-deps --pull never edge-init
edge_compose up -d --no-build --pull never --wait --wait-timeout 90 edge-runtime
```

日常启动执行 `up`。复查 `init` 时先停止 Runtime，再复用原卷执行 `edge-init`。启动只读取现有账本。`/healthz` 报告进程存活，`/readyz` 报告数据就绪，`/diagnostics` 提供脱敏状态。

```bash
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
```

### 重建容器并核对原卷

使用样例合成身份和首次初始化的干净测试卷执行 `seed`。只读检查输出安装标识、事实标识、Outbox 事件及文件 SHA-256。两处独立挂载分别保存账本及文件、测试身份登记库，数据目录中的 `staging` 和 `objects` 共用同一挂载。

```bash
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
```

负向验证使用另建的空目录，或仅替换合成 Node ID。两次都应得到 `/readyz` 503，复用正确配置后再核对原记录。

```bash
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
```

遇到挂载或绑定问题时，先停服务，再核对实际挂载路径、UID/GID、三项身份与原登记库。保留原卷及脱敏日志。已有安装丢失账本或登记库时按原环境的恢复流程处理。

### 断网冷启动

在隔离的 Debian 测试机预置镜像并保留完成初始化和夹具写入的卷。先停止 Runtime，再从测试机控制台阻断并确认外网出口。Compose 的 `network_mode: none` 隔离容器外网并保留回环。

```bash
edge_compose stop edge-runtime
```

断网后记录网络状态、镜像 ID、以下命令的输出及原卷证据。

```bash
edge_compose images edge-runtime
edge_compose up -d --no-build --pull never --wait --wait-timeout 90 edge-runtime
edge_probe /healthz 200
edge_probe /readyz 200
edge_fixture snapshot > var/es-01/offline.json
cmp var/es-01/before.json var/es-01/offline.json
```

上述步骤验收预置镜像后的离线运行。GPU 工作站、生产数据库与缓存、真实挂载及场馆 LAN 接口由对应设计和现场验收决定。
