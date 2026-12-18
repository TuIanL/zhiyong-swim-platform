# Proposal

## Why

2027 年 1 月中旬单场馆试点要求一次真实训练从创建走到报告生成。为争取 1 月初交付，先补齐断网时由场馆本地视频生成可复核报告数据的环节，给模型提供方和 ES-05 可独立验证的接口。

## What Changes

- 优先定义可替换的姿态适配协议，用官方 RTMO-l Body7 做真实推理，登记正式模型交付前的临时依赖 AG-M11。
- 提供 TuIan 维护的统一引擎和 Worker 调用边界，处理自由泳侧视视频，保留 AI 预标注，计算节奏与二维关节角度。免标定时速度、划幅不可用。
- 提议登记正式 Profile `freestyle.basic@1` 和最小报告数据契约，支持人工确认后由教练复核，再另行授权发布。
- 用 CPU 合成测试和少量授权视频验证本地链路，记录性能与准确率基线。六项待决内容见 [设计](design.md)。

## Capabilities

### New Capabilities

- `freestyle-analysis-engine`：模型适配、本地执行、单泳者选择、质量控制与可复现验收。

### Modified Capabilities

- `analysis-gateway-contract`：增补自由泳 Profile 和报告产物要求，沿用现有核心信封与全部场景。

## Impact

Apply 涉及独立引擎依赖、契约登记、样例与测试。项目负责人及受影响模块负责人评审后，先更新消费者校验，再启用新 Profile。ES-05 后续替换 AG-M04，个人工作台继续读取原 v1，Web 后续负责确认、复核、渲染与发布。遵循 ADR 0005、0006，沿用 analysis-result-ingest，不改权限。

本次仅提案。引擎交付不含 Edge Runtime 改动、相机采集、Cloud 任务表和路由（AG-M05）、同步下发与上行（AG-M06）、Web 页面或模型训练。

试点从创建到报告仍缺以下环节。Mike 承接 Edge 本地创建分析任务（ES-05）和双摄拼接。Cloud AnalysisTask 与结果存储由 AG-M05 承接，尚未起草。任务下发与结果上行由 AG-M06 承接，M4.3 未覆盖。人工确认、教练复核和报告页面由 Web 承接，尚未立项。
