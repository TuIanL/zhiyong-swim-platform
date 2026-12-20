const sessionPath = "/api/v1/console/session";

const login = document.querySelector<HTMLFormElement>("#login");
const keyInput = login?.querySelector<HTMLInputElement>("input");
const message = document.querySelector<HTMLElement>("#message");
const video = document.querySelector<HTMLVideoElement>("#recording-video");
video?.addEventListener("error", () => {
  if (message) message.textContent = "录像无法播放。请返回录像目录后重试。";
});
if (login && keyInput && message) {
  login.addEventListener("submit", async (event) => {
    event.preventDefault();
    const body = JSON.stringify({ key: keyInput.value });
    login.reset();
    const button = login.querySelector("button");
    if (button) button.disabled = true;
    try {
      const response = await fetch(sessionPath, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
      });
      if (response.ok) {
        location.reload();
        return;
      }
      const seconds = response.headers.get("Retry-After");
      message.textContent = response.status === 429 && seconds
        ? `请在 ${seconds} 秒后重试。`
        : "登录失败，请核对本机操作密钥。";
    } catch {
      message.textContent = "控制台连接失败，请重试。";
    } finally {
      if (button) button.disabled = false;
    }
  });
}

document.querySelector("#logout")?.addEventListener("click", async () => {
  try {
    const response = await fetch(sessionPath, { method: "DELETE" });
    if (response.ok || response.status === 401) {
      location.reload();
      return;
    }
  } catch {
    // 页面只展示固定消息。
  }
  if (message) message.textContent = "退出失败，请重试。";
});
