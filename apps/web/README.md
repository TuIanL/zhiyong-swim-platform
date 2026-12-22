# 教练端与学员端网页

React、Vite、TypeScript。教练首页是一座俯视的泳池，每名学员游到哪里就是分析到哪里；学员端是一本越往下越早的训练日志。

## 运行

```bash
npm install
npm run dev      # 演示数据，登录页可直接选身份
npm test
npm run build    # 先做类型检查
```

| 环境变量 | 取值 | 说明 |
|---|---|---|
| `VITE_DATA_MODE` | `mock`（默认）、`hybrid` | `hybrid` 时已有的接口连后端，`MOCKS.md` 里登记的仍用演示数据 |
| `VITE_ROUTER` | `memory` | 只给嵌在沙箱页面里的在线样稿用：没有地址栏，资源走相对路径 |

正式部署时，服务器要把未知路径都返回 `index.html`。

## 结构

- `src/app`：路由、权限守卫、登录状态、查询与汇总（`useRoster` 把名单、录像、任务、进度、报告合成一人一行）
- `src/features`：各个页面
- `src/scene`：水面着色器和动作示意骨架
- `src/api`、`src/mocks`：接口统一出口与演示实现，页面只从 `@/api` 取数据
- `src/styles/print.css`：报告导出 PDF 的 A4 版式，走浏览器打印

## 本地素材

`public/local-media/` 不进仓库。放入 `manifest.json` 后，按学员显示名使用本人的素材：`topview` 是俯视动画雪碧图，`side` 是侧面录像。没有素材的学员显示为光点和骨架示意。素材是真实学员影像，不要提交，也不要写真名。
