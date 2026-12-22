/** Mock 分析任务与训练任务的模拟节奏（engine.ts 与 seed.ts 共用）。 */

export const ENGINE_TICK_MS = 1200;

export interface ProgressStep {
  fraction: number;
  stage: string;
}

/** 每次 tick 推进一个进度检查点。 */
export const PROGRESS_PLAN: readonly ProgressStep[] = [
  { fraction: 0.06, stage: 'preprocess' },
  { fraction: 0.18, stage: 'preprocess' },
  { fraction: 0.34, stage: 'pose' },
  { fraction: 0.5, stage: 'pose' },
  { fraction: 0.66, stage: 'metrics' },
  { fraction: 0.8, stage: 'diagnostics' },
  { fraction: 0.92, stage: 'report' },
  { fraction: 0.98, stage: 'report' },
];

/** 训练课派发录像后，Edge 主机确认录像的模拟 tick 数。 */
export const RECORDING_ACK_TICKS = 2;

/** 原片调取请求从 requested 到 fulfilled 的模拟耗时（毫秒）。 */
export const MEDIA_SYNC_FULFILL_MS = 4500;

/**
 * Mock 模式下 getPlaybackUrl 返回的“播放地址”标记：
 * 前端据此渲染内嵌的模拟片段（Canvas 绘制，不依赖外部视频文件）。
 * 真实后端返回的是短时签名 URL，会走 <video>。
 */
export const DEMO_CLIP_URL = 'mock:demo-clip';
