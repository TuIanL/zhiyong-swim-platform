#!/usr/bin/env bash
set -euo pipefail
umask 077

script_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
bench_dir=${ES02_BENCH_DIR:-"$PWD/var/es02-bench"}
ffmpeg_version='7:7.1.6-0+deb13u1'
mediamtx_version='v1.22.1'
archive="mediamtx_${mediamtx_version}_linux_amd64.tar.gz"
archive_sha256='654fefeaefacec7af6b439ab918cddef24189111a50a6df23ee29aa0c0c31d13'
rtsp_url='rtsp://127.0.0.1:18554/es02'
srt_url='srt://127.0.0.1:18890?streamid=read:es02&latency=120000'

debian_amd64() {
    source /etc/os-release
    if [[ $ID != debian || $VERSION_ID != 13 || $(dpkg --print-architecture) != amd64 ]]; then
        printf '台架需要 Debian 13 amd64。\n' >&2
        return 1
    fi
}

check() {
    debian_amd64
    local installed
    installed=$(dpkg-query -W -f='${Version}' ffmpeg)
    [[ $installed == "$ffmpeg_version" ]]
    [[ $("$bench_dir/mediamtx" --version) == "$mediamtx_version" ]]
    printf 'Debian %s %s\n' "$(cat /etc/debian_version)" "$(dpkg --print-architecture)"
    printf 'ffmpeg/ffprobe Debian package %s\n' "$installed"
    ffmpeg -version | sed -n '1p'
    ffprobe -version | sed -n '1p'
    printf 'MediaMTX %s\n' "$mediamtx_version"
    ffmpeg -hide_banner -demuxers | grep -E '[[:space:]]rtsp[[:space:]]'
    ffmpeg -hide_banner -protocols | grep -Ex '[[:space:]]+srt'
    ffmpeg -hide_banner -muxers | grep -E '[[:space:]]mp4[[:space:]]'
    ffmpeg -hide_banner -decoders | grep -E '[[:space:]]h264[[:space:]]'
    ffmpeg -hide_banner -encoders | grep -E '[[:space:]]libx264[[:space:]]'
    python3 --version
}

prepare() (
    debian_amd64
    if [[ $(dpkg-query -W -f='${Version}' ffmpeg 2>/dev/null || true) != "$ffmpeg_version" || ! -s /etc/ssl/certs/ca-certificates.crt ]] ||
        ! command -v curl >/dev/null || ! command -v python3 >/dev/null; then
        sudo apt-get update
        sudo apt-get install --no-install-recommends "ffmpeg=$ffmpeg_version" ca-certificates curl python3
    fi
    mkdir -p -- "$bench_dir"
    local tmp
    tmp=$(mktemp -d "$bench_dir/install.XXXXXXXX")
    trap 'rm -f -- "$tmp/$archive" "$tmp/mediamtx"; rmdir -- "$tmp"' EXIT
    if [[ -f "$bench_dir/$archive" ]]; then
        cp -- "$bench_dir/$archive" "$tmp/$archive"
    else
        curl --fail --location --silent --show-error --retry 2 --max-time 120 \
            "https://github.com/bluenviron/mediamtx/releases/download/$mediamtx_version/$archive" \
            -o "$tmp/$archive"
    fi
    printf '%s  %s\n' "$archive_sha256" "$tmp/$archive" | sha256sum --check
    tar -xzf "$tmp/$archive" -C "$tmp" mediamtx
    install -m 0755 -- "$tmp/mediamtx" "$bench_dir/mediamtx"
    check
)

publish() {
    local fixture=$1
    exec ffmpeg -nostdin -hide_banner -loglevel warning -stream_loop -1 -re -i "$fixture" \
        -map 0:v:0 -c copy -rtsp_transport tcp -f rtsp "$rtsp_url"
}

capture() {
    local protocol=$1 output=$2
    local url
    local -a options=()
    case $protocol in
        rtsp) url=$rtsp_url; options=(-rtsp_transport tcp) ;;
        srt) url=$srt_url ;;
        *) printf '协议须为 rtsp 或 srt。\n' >&2; return 2 ;;
    esac
    timeout 35s ffmpeg -nostdin -hide_banner -loglevel error -n "${options[@]}" -i "$url" \
        -map 0:v:0 -t 6 -c copy -f mp4 "$output"
    ffmpeg -nostdin -hide_banner -v error -xerror -i "$output" -map 0:v:0 -f null -
    ffprobe -v error -show_streams -show_format -of json "$output" > "$output.json"
    ffprobe -v error -select_streams v:0 -skip_frame nokey -show_frames \
        -show_entries frame=best_effort_timestamp_time -of json "$output" > "$output.keyframes.json"
    python3 - "$output" <<'PY'
import json
import sys
from decimal import Decimal
from pathlib import Path

output = Path(sys.argv[1])
probe = json.loads(Path(f"{output}.json").read_text())
frames = json.loads(Path(f"{output}.keyframes.json").read_text())["frames"]
stream, = probe["streams"]
format_info = probe["format"]
timestamps = [Decimal(frame["best_effort_timestamp_time"]) for frame in frames]
gaps = [end - start for start, end in zip(timestamps, timestamps[1:])]
assert stream["codec_name"] == "h264", stream["codec_name"]
assert "mp4" in format_info["format_name"].split(","), format_info["format_name"]
assert stream["r_frame_rate"] == "25/1", stream["r_frame_rate"]
assert Decimal(format_info["duration"]) >= 5, format_info["duration"]
assert gaps and all(0 < gap <= 2 for gap in gaps), gaps
assert 0 < int(format_info["bit_rate"]) <= 8_000_000, format_info["bit_rate"]
print(
    f"{output.name}: {stream['codec_name']} {stream['width']}x{stream['height']}, "
    f"{stream['r_frame_rate']} fps, {format_info['duration']} s, "
    f"{format_info['size']} bytes, {format_info['bit_rate']} bit/s, max GOP {max(gaps)} s"
)
PY
    sha256sum -- "$output"
}

fixture() {
    ffmpeg -nostdin -hide_banner -loglevel error -n -f lavfi \
        -i 'testsrc2=size=640x360:rate=25' -t 8 -an \
        -c:v libx264 -preset ultrafast -tune zerolatency -g 50 \
        -pix_fmt yuv420p -x264-params 'scenecut=0' "$1"
}

record_capture() {
    local protocol=$1 url=$2 run=$3
    mkdir -m 0700 -- "$run/$protocol"
    EDGE_PROFILE=isolated EDGE_RECORD_SOURCE="$url" timeout 90s python -m edge_runtime.cli record \
        --scratch-dir "$run/$protocol" --seconds 26 | tee "$run/$protocol-segments.jsonl"
    python - "$run/$protocol-segments.jsonl" <<'PY'
import json
import stat
import sys
from pathlib import Path

events = [json.loads(line) for line in Path(sys.argv[1]).read_text().splitlines()]
run = Path(events[0]["directory"])
segments = events[1:]
assert stat.S_IMODE(run.stat().st_mode) == 0o700
assert len(segments) >= 3, segments
assert all(8 <= segment["duration_seconds"] <= 12 for segment in segments[:2]), segments
for segment in segments:
    assert segment["event"] == "segment_sealed", segment
    path = run / segment["name"]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert 0 < path.stat().st_size == segment["bytes"] <= 16 * 1024 * 1024, segment
PY
}

record_backlog() {
    local protocol=$1 url=$2 run=$3
    timeout 90s python - "$protocol" "$url" "$run" <<'PY' | tee "$run/$protocol-backlog.jsonl"
import hashlib
import json
import sys
import time
from pathlib import Path

from edge_runtime.recording import RecordingError, record_segments

protocol, url, scratch_dir = sys.argv[1:]
for reason, options in (
    ("recording_pending_limit", {"max_pending": 1}),
    ("recording_scratch_limit", {"max_scratch_bytes": 3 * 1024 * 1024}),
):
    events = []
    accepted = []

    def report(event):
        events.append(event)
        print(json.dumps(event), flush=True)

    def accept(segment, content):
        assert type(content) is bytes and len(content) == segment["bytes"]
        accepted.append((segment["name"], hashlib.sha256(content).hexdigest()))
        if reason == "recording_pending_limit":
            time.sleep(1)

    try:
        record_segments(url, scratch_dir, 30, report, accept=accept, **options)
    except RecordingError as error:
        assert str(error) == reason, str(error)
    else:
        raise AssertionError(f"recording did not stop at {reason}")

    start, *sealed = events
    directory = Path(start["directory"])
    assert sealed and len(sealed) == len(accepted), events
    files = sorted(directory.glob("segment-*.mp4"))
    disk_bytes = sum(path.stat().st_size for path in files)
    if "max_scratch_bytes" in options:
        assert disk_bytes >= options["max_scratch_bytes"], disk_bytes
    else:
        assert len(files) > options["max_pending"], files
    for event, (name, digest) in zip(sealed, accepted):
        assert event["event"] == "segment_sealed" and event["sha256"] == digest
        assert event["name"] == name
        with (directory / name).open("rb") as retained:
            assert hashlib.file_digest(retained, "sha256").hexdigest() == digest
    print(json.dumps({"event": "backlog_verified", "protocol": protocol, "reason": reason,
                      "retained_sealed": len(sealed), "scratch_bytes": disk_bytes}), flush=True)
PY
}

acceptance_case() {
    local protocol=$1 run=$2 name=$3 script=$4
    shift 4
    {
        printf '{"event":"case_started","case":"%s","utc":"%s"}\n' "$name" "$(date -u +%FT%TZ)"
        timeout 110s python "$script_dir/$script" "$@"
        printf '{"event":"case_passed","case":"%s","utc":"%s"}\n' "$name" "$(date -u +%FT%TZ)"
    } | tee "$run/$protocol-$name.jsonl"
}

smoke() (
    local run source_pid='' server_pid=''
    check
    if (exec 3<>/dev/tcp/127.0.0.1/18554) 2>/dev/null; then
        printf 'RTSP 测试端口已经在使用。\n' >&2
        exit 1
    fi
    run=$(mktemp -d "$bench_dir/run.XXXXXXXX")
    printf '证据目录 %s\n' "$run"
    cleanup() {
        if [[ -n $source_pid ]]; then
            kill -CONT "$source_pid" 2>/dev/null || true
            kill "$source_pid" 2>/dev/null || true
            wait "$source_pid" 2>/dev/null || true
        fi
        if [[ -n $server_pid ]]; then kill "$server_pid" 2>/dev/null || true; wait "$server_pid" 2>/dev/null || true; fi
    }
    trap cleanup EXIT
    trap 'exit 130' INT
    trap 'exit 143' TERM
    fixture "$run/source.mp4"
    local read_timeout=10s
    if [[ ${1:-} == watchdog || ${1:-} == reconnect || ${1:-} == identity || ${1:-} == acceptance ]]; then read_timeout=30s; fi
    MTX_READTIMEOUT="$read_timeout" "$bench_dir/mediamtx" "$script_dir/mediamtx.yml" > "$run/server.log" 2>&1 &
    server_pid=$!
    for _ in {1..40}; do
        kill -0 "$server_pid"
        if (exec 3<>/dev/tcp/127.0.0.1/18554) 2>/dev/null; then break; fi
        sleep 0.25
    done
    publish "$run/source.mp4" > "$run/source.log" 2>&1 &
    source_pid=$!
    sleep 2
    if [[ ${1:-} == record ]]; then
        record_capture rtsp "$rtsp_url" "$run"
        record_capture srt "$srt_url" "$run"
        return
    fi
    if [[ ${1:-} == backlog ]]; then
        record_backlog rtsp "$rtsp_url" "$run"
        record_backlog srt "$srt_url" "$run"
        return
    fi
    if [[ ${1:-} == watchdog ]]; then
        timeout 90s python "$script_dir/watchdog_smoke.py" rtsp "$rtsp_url" "$run" "$source_pid" | tee "$run/rtsp-watchdog.jsonl"
        timeout 90s python "$script_dir/watchdog_smoke.py" srt "$srt_url" "$run" "$source_pid" | tee "$run/srt-watchdog.jsonl"
        return
    fi
    if [[ ${1:-} == reconnect ]]; then
        timeout 120s python "$script_dir/reconnect_smoke.py" rtsp "$rtsp_url" "$run" "$source_pid" | tee "$run/rtsp-reconnect.jsonl"
        timeout 120s python "$script_dir/reconnect_smoke.py" srt "$srt_url" "$run" "$source_pid" | tee "$run/srt-reconnect.jsonl"
        return
    fi
    if [[ ${1:-} == publication ]]; then
        timeout 100s python "$script_dir/publication_smoke.py" rtsp "$rtsp_url" "$run" | tee "$run/rtsp-publication.jsonl"
        timeout 100s python "$script_dir/publication_smoke.py" srt "$srt_url" "$run" | tee "$run/srt-publication.jsonl"
        return
    fi
    if [[ ${1:-} == identity ]]; then
        timeout 110s python "$script_dir/identity_smoke.py" rtsp "$rtsp_url" "$run" "$source_pid" | tee "$run/rtsp-identity.jsonl"
        timeout 110s python "$script_dir/identity_smoke.py" srt "$srt_url" "$run" "$source_pid" | tee "$run/srt-identity.jsonl"
        return
    fi
    if [[ ${1:-} == acceptance ]]; then
        local protocol=$2 url
        case $protocol in
            rtsp) url=$rtsp_url ;;
            srt) url=$srt_url ;;
            *) printf '协议须为 rtsp 或 srt。\n' >&2; exit 2 ;;
        esac
        printf '{"event":"acceptance_workspace","path":"%s","protocol":"%s"}\n' "$run" "$protocol"
        acceptance_case "$protocol" "$run" normal publication_smoke.py "$protocol" "$url" "$run"
        acceptance_case "$protocol" "$run" recovery identity_smoke.py "$protocol" "$url" "$run" "$source_pid"

        kill "$source_pid"
        wait "$source_pid" || true
        source_pid=''
        if [[ $protocol == rtsp ]]; then
            acceptance_case "$protocol" "$run" eof-recovery identity_smoke.py "$protocol" "$url" "$run" --restart-publisher
        fi
        ffmpeg -nostdin -v error -f lavfi -i 'nullsrc=size=640x360:rate=25,noise=alls=100:allf=t+u' \
            -t 2 -an -c:v libx264 -preset ultrafast -tune zerolatency -qp 12 -g 50 -sc_threshold 0 "$run/oversize-source.mp4"
        ffprobe -v error -show_entries format=duration,bit_rate -of json "$run/oversize-source.mp4" \
            | tee "$run/$protocol-oversize-source.json"
        publish "$run/oversize-source.mp4" > "$run/oversize-source.log" 2>&1 &
        source_pid=$!
        sleep 2
        acceptance_case "$protocol" "$run" oversize oversize_smoke.py "$protocol" "$url" "$run"
        return
    fi
    capture rtsp "$run/rtsp.mp4"
    capture srt "$run/srt.mp4"
    kill "$source_pid"
    wait "$source_pid" || true
    source_pid=''
    if timeout 8s ffprobe -v error -rtsp_transport tcp "$rtsp_url" > "$run/source-stopped.log" 2>&1; then
        printf '停止源后仍可拉取 RTSP。\n' >&2
        exit 1
    fi
    printf '源停止后 RTSP 拉取失败，符合预期。\n'
    publish "$run/source.mp4" > "$run/source-restarted.log" 2>&1 &
    source_pid=$!
    sleep 2
    capture rtsp "$run/rtsp-restarted.mp4"
    capture srt "$run/srt-restarted.mp4"
)

case ${1:-} in
    prepare) prepare ;;
    check) check ;;
    serve) exec "$bench_dir/mediamtx" "$script_dir/mediamtx.yml" ;;
    fixture) fixture "${2:?需要输出 MP4 路径}" ;;
    publish) publish "${2:?需要合成视频路径}" ;;
    capture) capture "${2:?需要协议}" "${3:?需要输出 MP4 路径}" ;;
    smoke) smoke ;;
    record-smoke) smoke record ;;
    record-backlog-smoke) smoke backlog ;;
    record-watchdog-smoke) smoke watchdog ;;
    record-reconnect-smoke) smoke reconnect ;;
    record-publication-smoke) smoke publication ;;
    record-identity-smoke) smoke identity ;;
    record-acceptance) smoke acceptance "${2:?需要协议 rtsp 或 srt}" ;;
    *) printf '用法：bash bench.sh {prepare|check|serve|fixture|publish|capture|smoke|record-smoke|record-backlog-smoke|record-watchdog-smoke|record-reconnect-smoke|record-publication-smoke|record-identity-smoke|record-acceptance}\n' >&2; exit 2 ;;
esac
