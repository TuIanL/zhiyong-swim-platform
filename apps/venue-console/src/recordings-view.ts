import { type DirectoryResult, recordingContentUrl, recordingQuery, recordingsPage } from "./recordings.js";

const messages = {
  invalid_recording_query: "分页参数无效。",
  media_unavailable: "媒体服务不可用。",
  media_busy: "媒体服务繁忙，请稍后重试。",
  runtime_not_ready: "Edge Runtime 未就绪。",
  invalid_recording_response: "Edge Runtime 返回的录像目录无效。",
};

export function recordingsView(result: DirectoryResult, limit: number): string {
  let content: string;
  if (result.status !== 200) {
    content = `<p role="status">${messages[result.body.error]}</p><a href="${recordingsPage}">重新打开目录</a>`;
  } else if (result.body.items.length === 0) {
    content = `<p role="status">暂无已发布录像。</p>`;
  } else {
    const rows = result.body.items.map((item) => `
      <tr>
        <td>${item.file_id}</td>
        <td>${item.device_id}</td>
        <td><time datetime="${item.occurred_at}">${item.occurred_at}</time></td>
        <td>${item.expected_size_bytes.toLocaleString("zh-CN")} 字节</td>
        <td><a href="${recordingsPage}/${item.file_id}">播放录像</a></td>
      </tr>`).join("");
    const cursor = result.body.next_cursor;
    const next = cursor === null ? "" : `<a rel="next" href="${recordingsPage}?${recordingQuery(limit, cursor).replaceAll("&", "&amp;")}">下一页</a>`;
    content = `<table>
      <thead><tr><th scope="col">文件标识</th><th scope="col">设备</th><th scope="col">账本时间</th><th scope="col">预期大小</th><th scope="col">回放</th></tr></thead>
      <tbody>${rows}</tbody>
    </table>${next}`;
  }
  return `<p><a href="/">返回健康状态</a></p>
    <section aria-labelledby="recordings-title">
      <h2 id="recordings-title">录像目录</h2>
      ${content}
    </section>
    <button id="logout" type="button">退出</button>`;
}

export function playbackView(fileId: string): string {
  return `<p><a href="${recordingsPage}">返回录像目录</a></p>
    <section aria-labelledby="playback-title">
      <h2 id="playback-title">录像回放</h2>
      <p>文件标识 <code>${fileId}</code></p>
      <video id="recording-video" controls preload="none" src="${recordingContentUrl(fileId)}"></video>
    </section>
    <button id="logout" type="button">退出</button>`;
}
