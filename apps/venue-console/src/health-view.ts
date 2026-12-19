import type { HealthReading, RuntimeHealth, RuntimeHealthError } from "./health.js";

export const healthErrorStatus: Record<RuntimeHealthError, number> = {
  runtime_unavailable: 503,
  runtime_invalid_response: 502,
  runtime_timeout: 504,
};

const errorMessages: Record<RuntimeHealthError, string> = {
  runtime_unavailable: "无法连接 Edge Runtime。",
  runtime_invalid_response: "Edge Runtime 返回的健康状态无效。",
  runtime_timeout: "检查 Edge Runtime 健康状态超时。",
};

const runtimeStates: Record<RuntimeHealth["state"], string> = {
  uninitialized: "未初始化",
  recovering: "恢复中",
  recovery_required: "需要恢复",
  identity_mismatch: "节点身份不匹配",
  not_ready: "未就绪",
  ready: "就绪",
};

export function healthView(reading: HealthReading, mock: boolean): string {
  const failure = "error" in reading;
  const message = failure ? `<p role="status">${errorMessages[reading.error]}</p>` : "";
  const edge = failure ? "未确认" : "存活";
  const readiness = failure ? "未确认" : reading.ready ? "就绪" : "未就绪";
  const detail = failure ? "未确认" : runtimeStates[reading.state];
  const sync = failure ? "未确认" : reading.sync === "paused" ? "已暂停" : "可用";
  return `
    <p>${mock ? "Mock 模式 · " : ""}本机只读</p>
    <section aria-labelledby="health-title">
      <h2 id="health-title">Edge 健康状态</h2>
      ${message}
      <dl>
        <dt>Runtime 存活</dt><dd id="edge-alive">${edge}</dd>
        <dt>本地账本</dt><dd id="edge-ready">${readiness}</dd>
        <dt>运行状态</dt><dd id="edge-state">${detail}</dd>
        <dt>云同步</dt><dd id="edge-sync">${sync}</dd>
      </dl>
      <form method="get" action="/">
        <button type="submit">重新检查</button>
      </form>
    </section>
    <p><a href="/recordings">打开录像目录</a></p>
    <button id="logout" type="button">退出</button>`;
}
