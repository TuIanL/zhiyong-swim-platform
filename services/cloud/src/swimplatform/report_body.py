"""Cloud 报告 v1。只消费已验证的结构化结果。"""

from .analysis_contract import validate

# MOCK(AG-M11): 与公开基线登记值同步。
BASELINE = "090096ca90f29163cc4f67137dcc0cd4b2ee95ea0af11764fbfda88dd2ae1140"
DISPLAY_V1 = {
    "metrics": {
        "freestyle." + k: v
        for k, v in {
            "cycle_rate": "划频",
            "left_elbow_mean": "左肘平均角度",
            "right_elbow_mean": "右肘平均角度",
            "left_knee_mean": "左膝平均角度",
            "right_knee_mean": "右膝平均角度",
            "speed": "游速",
            "stroke_length": "划幅",
        }.items()
    },
    "units": {"{cycle}.min-1": "次/分", "deg": "°", "m.s-1": "m/s", "m": "m"},
    "reasons": {
        "uncalibrated": "未做距离标定",
        "insufficient_cycles": "有效划水周期不足",
        "insufficient_points": "有效关键点不足",
        "zero_length": "关键点重合，无法计算角度",
        "occluded": "关节被遮挡",
        "low_confidence": "识别置信度低",
    },
    "gate": {
        "passed": "核心指标齐全。通过不代表数值准确，请对照原片复核。",
        "degraded": "部分核心指标缺失，只能部分参考。",
    },
    "checks": {
        "core_passed": "近侧肘、膝角度和划频均有数值",
        "core_degraded": "近侧肘、膝角度或划频有缺失",
    },
    "diagnostics": {
        "freestyle.target_ambiguous": (
            "部分画面无法确定目标学员",
            "这些画面里系统没能确定要跟踪的人，相关指标请对照原片复核。",
        ),
        "freestyle.side_uncertain": (
            "无法判断近镜头一侧",
            "左右两侧可见程度相同，左右侧指标请对照原片复核。",
        ),
        "freestyle.visibility": (
            "部分关节看不清",
            "近镜头一侧的有效关键点不足，角度和划频请对照原片复核。",
        ),
        "freestyle.direction_changed": (
            "视频里有往返方向",
            "两个方向靠近镜头的一侧不同，左右侧角度请对照原片复核。",
        ),
        "freestyle.cycle_support": (
            "划频依据不足",
            "可用的划水周期较少，或周期间隔差异较大，划频请对照原片核对。",
        ),
    },
    "confirmation": "关键点由模型自动识别，未经人工逐帧确认",
    "mock": "Mock / 非真实分析",
    "baseline": "临时基线模型（AG-M11）",
    "formal": "正式模型",
    "unknown": "暂无说明，请对照原片复核。",
    "reason": "暂不可用（代码 {}）",
    "diagnostic": "未登记诊断（{}）",
    "check": "未登记检查项（{}）",
}


def metric(item):
    d = DISPLAY_V1
    k, u = item["metric_key"], item.get("unit")
    row = dict(
        item, display_name=d["metrics"].get(k, k), unit_display=d["units"].get(u, u)
    )
    if item["availability"] != "available":
        code = item["reason_code"]
        row["reason_text"] = d["reasons"].get(code, d["reason"].format(code))
    return row


def diagnostic(item):
    d = DISPLAY_V1
    k = item["diagnostic_key"]
    title, text = d["diagnostics"].get(k, (d["diagnostic"].format(k), d["unknown"]))
    return dict(item, title=title, text=text)


def derive(result, receipt, snapshot, task):
    d = DISPLAY_V1
    manifest = result["version_manifest"]
    provenance = dict(kind=manifest["provenance"]["kind"])
    if provenance["kind"] == "mock":
        provenance.update(placeholder_id="AG-M01", label=d["mock"])
        notice = d["mock"] + "（AG-M01）"
    elif any(m.get("sha256") == BASELINE for m in manifest["models"]):
        notice = d["baseline"]
    else:
        notice = d["formal"]
    gate = result["quality_gate"]
    checks = []
    for item in gate["checks"]:
        code = item["detail_code"]
        checks.append(
            dict(
                item, text=d["checks"].get(code, d["check"].format(code) + d["unknown"])
            )
        )
    summary = " · ".join(
        [
            manifest["pipeline"]["version"],
            *(m["name"] + " " + m["version"] for m in manifest["models"]),
            manifest["engine_build"],
        ]
    )
    body = dict(
        report_schema_id="cloud-report",
        report_schema_version="1",
        display_rules_version="1",
        generated_at=receipt["accepted_at"],
        binding={
            **{
                k: receipt[k]
                for k in (
                    "analysis_task_id",
                    "analysis_run_id",
                    "attempt",
                    "result_digest",
                )
            },
            **{k: snapshot[k] for k in ("input_id", "input_revision")},
            **result["analysis_profile"],
            "session_id": task["session_id"],
            "capture_id": task["capture_id"],
        },
        provenance=provenance,
        model_notice=notice,
        confirmation_state="pending_confirmation",
        confirmation_text=d["confirmation"],
        quality_gate=dict(
            gate,
            checks=checks,
            summary_text=d["gate"].get(gate["status"], gate["status"]),
        ),
        metrics=list(map(metric, result["metrics"])),
        diagnostics=list(map(diagnostic, result["diagnostics"])),
        evidence=result["evidence"],
        version_manifest=manifest,
        version_summary=" ".join(summary.splitlines()),
    )
    validate("cloud-report", body, "#/$defs/body")
    return body
