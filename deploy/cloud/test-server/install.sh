#!/bin/bash
# 智泳云枢 Cloud 测试环境：首次安装（可重复执行）。以 root 在 Debian 13 上运行。
# 只装基础设施；代码版本由 zhiyong-cloud deploy <提交号> 部署。
set -euo pipefail
umask 022
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
HERE=$(cd "$(dirname "$0")" && pwd)
APP=/opt/zhiyong-cloud ETC=/etc/zhiyong-cloud DATA=/var/lib/zhiyong-cloud
RUSTFS_SHA=1f4b90786123804ed95bf18d9314f5946d8ade1e8ca7588fac226007096a05f9
FFMPEG_SHA=8684f4b00f94b85461884c3719382f1261f0d9eb3d59640a1f4ac0873616f968

echo "== 交换空间"
if ! swapon --show=NAME --noheadings | grep -q .; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi
echo 'vm.swappiness=10' > /etc/sysctl.d/60-zhiyong-cloud.conf
sysctl -q -p /etc/sysctl.d/60-zhiyong-cloud.conf

echo "== 资源上限：测试环境合计最多 1100 MB，保住原型网站"
cat > /etc/systemd/system/zhiyongtest.slice <<'U'
[Unit]
Description=Zhiyong Cloud test environment
[Slice]
MemoryHigh=950M
MemoryMax=1100M
CPUWeight=50
U
mkdir -p /etc/systemd/system/postgresql@17-main.service.d
printf '[Service]\nSlice=zhiyongtest.slice\n' > /etc/systemd/system/postgresql@17-main.service.d/zhiyong.conf
systemctl daemon-reload

echo "== 系统包"
apt-get update -qq
apt-get install -y -qq --no-install-recommends postgresql-17 python3-venv unzip xz-utils gcc make libc6-dev >/dev/null
cat > /etc/postgresql/17/main/conf.d/zhiyong.conf <<'U'
listen_addresses = '127.0.0.1'
max_connections = 40
shared_buffers = 64MB
effective_cache_size = 256MB
work_mem = 4MB
maintenance_work_mem = 32MB
max_wal_size = 256MB
jit = off
U
systemctl restart postgresql@17-main

echo "== 账号与目录"
id zhiyong >/dev/null 2>&1 || useradd --system --home-dir $DATA --shell /usr/sbin/nologin zhiyong
id zhiyong-rustfs >/dev/null 2>&1 || useradd --system --home-dir $DATA/rustfs --shell /usr/sbin/nologin zhiyong-rustfs
install -d $APP $APP/bin $APP/releases $APP/src $DATA
install -d -m 700 $ETC $DATA/backups
install -d -m 700 -o zhiyong-rustfs -g zhiyong-rustfs $DATA/rustfs

echo "== RustFS 1.0.5"
if ! echo "$RUSTFS_SHA  $APP/bin/rustfs" | sha256sum -c --status 2>/dev/null; then
  curl -fL --retry 5 --retry-all-errors -C - -sS -o $APP/src/rustfs.zip \
    https://github.com/rustfs/rustfs/releases/download/1.0.5/rustfs-linux-x86_64-musl-v1.0.5.zip
  rm -rf $APP/src/rustfs && mkdir $APP/src/rustfs && unzip -q $APP/src/rustfs.zip -d $APP/src/rustfs
  F=$(find $APP/src/rustfs -type f -name rustfs | head -1)
  echo "$RUSTFS_SHA  $F" | sha256sum -c -
  install -m 755 "$F" $APP/bin/rustfs
  rm -rf $APP/src/rustfs $APP/src/rustfs.zip
fi

echo "== ffprobe 6.1.1（代码锁定此版本，Debian 自带的是 7.x）"
if ! $APP/bin/ffprobe -version 2>/dev/null | head -1 | grep -q '^ffprobe version 6.1.1'; then
  cd $APP/src
  curl -fsSL -o ffmpeg.tar.xz https://mirrors.aliyun.com/ubuntu/pool/universe/f/ffmpeg/ffmpeg_6.1.1.orig.tar.xz
  echo "$FFMPEG_SHA  ffmpeg.tar.xz" | sha256sum -c -
  tar xf ffmpeg.tar.xz && cd ffmpeg-6.1.1
  ./configure --disable-everything --disable-autodetect --disable-network --disable-doc --disable-x86asm \
    --disable-ffmpeg --disable-ffplay --enable-ffprobe --enable-small --enable-demuxers --enable-parsers \
    --enable-decoder=h264,hevc,aac --enable-protocol=file,pipe >/dev/null
  nice -n 19 make -j2 ffprobe >/dev/null 2>&1
  install -m 755 ffprobe $APP/bin/ffprobe
  cd / && rm -rf $APP/src/ffmpeg-6.1.1 $APP/src/ffmpeg.tar.xz
fi

echo "== 随机密钥（只在本机生成，已存在则不动）"
rnd() { python3 -c 'import secrets;print(secrets.token_hex(24))'; }
if [ ! -f $ETC/cloud.env ]; then
  APPW=$(rnd) MIGW=$(rnd) AK=TEST$(python3 -c 'import secrets;print(secrets.token_hex(8).upper())') SK=$(rnd)
  (umask 077
   cat > $ETC/rustfs.env <<U
RUSTFS_ACCESS_KEY=$AK
RUSTFS_SECRET_KEY=$SK
RUSTFS_ADDRESS=127.0.0.1:19000
RUSTFS_CONSOLE_ENABLE=false
RUSTFS_CHECK_UPDATE=false
RUSTFS_OBS_LOGGER_LEVEL=error
U
   printf 'SWIM_MIGRATION_DATABASE_URL=postgresql+psycopg://swim_migrate:%s@127.0.0.1:5432/swim_cloud_test\n' "$MIGW" > $ETC/migrate.env
   cat > $ETC/cloud.env <<U
SWIM_CLOUD_DATABASE_URL=postgresql+psycopg://swim_app:$APPW@127.0.0.1:5432/swim_cloud_test
SWIM_MEDIA_ENABLED=true
SWIM_MEDIA_ENVIRONMENT=development
SWIM_MEDIA_PROFILE=s3
SWIM_MEDIA_ENDPOINT_URL=http://127.0.0.1:19000
SWIM_MEDIA_REGION=us-east-1
SWIM_MEDIA_BUCKET=swim-cloud-test
SWIM_MEDIA_ACCESS_KEY=$AK
SWIM_MEDIA_SECRET_KEY=$SK
SWIM_MEDIA_FFPROBE_PATH=$APP/bin/ffprobe
SWIM_ANALYSIS_MOCK_ENABLED=false
U
  )
fi

echo "== 数据库：迁移身份与应用身份分开"
APPW=$(sed -nE 's#^SWIM_CLOUD_DATABASE_URL=.*swim_app:([0-9a-f]+)@.*#\1#p' $ETC/cloud.env)
MIGW=$(sed -nE 's#^SWIM_MIGRATION_DATABASE_URL=.*swim_migrate:([0-9a-f]+)@.*#\1#p' $ETC/migrate.env)
cd /
runuser -u postgres -- psql -qAtX -v ON_ERROR_STOP=1 >/dev/null <<U
DO \$\$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='swim_migrate') THEN CREATE ROLE swim_migrate LOGIN; END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='swim_app') THEN CREATE ROLE swim_app LOGIN; END IF;
END \$\$;
ALTER ROLE swim_migrate PASSWORD '$MIGW';
ALTER ROLE swim_app PASSWORD '$APPW';
ALTER ROLE swim_migrate SET search_path = swim_cloud;
ALTER ROLE swim_app SET search_path = swim_cloud;
SELECT 'CREATE DATABASE swim_cloud_test ENCODING ''UTF8'' LC_COLLATE ''C.UTF-8'' LC_CTYPE ''C.UTF-8'' TEMPLATE template0' WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname='swim_cloud_test') \gexec
REVOKE ALL ON DATABASE swim_cloud_test FROM PUBLIC;
GRANT CONNECT ON DATABASE swim_cloud_test TO swim_migrate, swim_app;
\c swim_cloud_test
CREATE SCHEMA IF NOT EXISTS swim_cloud AUTHORIZATION swim_migrate;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
REVOKE ALL ON SCHEMA swim_cloud FROM PUBLIC;
GRANT USAGE ON SCHEMA swim_cloud TO swim_app;
U

echo "== 服务"
HARD='NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
Restart=on-failure
RestartSec=5
Slice=zhiyongtest.slice
OOMScoreAdjust=500'
cat > /etc/systemd/system/zhiyong-rustfs.service <<U
[Unit]
Description=Zhiyong Cloud test: RustFS object storage (localhost only)
After=network.target
[Service]
User=zhiyong-rustfs
EnvironmentFile=$ETC/rustfs.env
ExecStart=$APP/bin/rustfs $DATA/rustfs
ReadWritePaths=$DATA/rustfs
WorkingDirectory=$DATA/rustfs
$HARD
[Install]
WantedBy=multi-user.target
U
for S in api worker; do
  if [ $S = api ]; then CMD="-m uvicorn swimplatform.main:create_app --factory --host 127.0.0.1 --port 18200"
  else CMD="-m swimplatform.cli media-worker"; fi
  cat > /etc/systemd/system/zhiyong-cloud-$S.service <<U
[Unit]
Description=Zhiyong Cloud test: $S (localhost only)
After=network.target postgresql@17-main.service zhiyong-rustfs.service
Wants=postgresql@17-main.service zhiyong-rustfs.service
[Service]
User=zhiyong
EnvironmentFile=$ETC/cloud.env
WorkingDirectory=$APP/current/src
ExecStart=$APP/current/venv/bin/python $CMD
Environment=PYTHONDONTWRITEBYTECODE=1
$HARD
[Install]
WantedBy=multi-user.target
U
done
install -m 755 "$HERE/zhiyong-cloud" /usr/local/sbin/zhiyong-cloud
install -m 644 "$HERE/smoke.py" "$HERE/bucket.py" $APP/bin/
systemctl daemon-reload
systemctl enable -q --now zhiyong-rustfs
echo "安装完成"
