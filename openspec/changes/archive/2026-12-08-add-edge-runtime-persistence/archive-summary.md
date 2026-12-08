# M4.2 归档结论

2026-12-08，项目负责人批准合并并归档 M4.2 Edge Runtime 持久化变更。变更 40/40 项完成；9 条需求、54 个场景同步至[主规格](../../../specs/edge-runtime-persistence/spec.md)。归档保留此前各轮结果，不把历史的未通过结论改写为当时已通过。

- 独立复审以 [f43c37d](https://github.com/TuIanL/zhiyong-swim-platform/commit/f43c37dd6bdb7062061853ce5dc5073869421e3a) 为最终实现基线，在 macOS 隔离验收范围内原 15 项阻断通过或获建议关闭；W8 定向测试 21 项通过，Edge 全量 138 项通过。S1 建议留待后续评审。
- [Cloud CI](https://github.com/TuIanL/zhiyong-swim-platform/actions/runs/48027375462) 为兼容性回归，不代替 Edge 验收。
- 本次归档不代表此 W8 版本已通过 Linux 实测、真实场馆已联调、真实 Cloud 同步已验收或已部署。ES-01 仍独立跟踪；不在此处签收。
