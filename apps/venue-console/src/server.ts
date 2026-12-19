import { createConsoleServer } from "./app.js";
import { consolePort, edgePort, loopbackHost } from "./config.js";
import { mediaToken } from "./recordings.js";
import { operatorKey } from "./session.js";

try {
  const runtimePort = edgePort(process.env.VENUE_CONSOLE_EDGE_PORT);
  const token = runtimePort === undefined ? undefined : mediaToken(process.env.EDGE_LOCAL_MEDIA_TOKEN);
  const server = createConsoleServer(operatorKey(process.env.VENUE_CONSOLE_OPERATOR_KEY), undefined, runtimePort, token);
  server.on("error", () => {
    process.stderr.write("场馆控制台启动失败，请检查回环端口配置\n");
    process.exitCode = 1;
  });
  server.listen(consolePort(process.env.VENUE_CONSOLE_PORT), loopbackHost, () => {
    const address = server.address();
    if (address && typeof address !== "string") {
      const mode = runtimePort === undefined ? " Mock" : "";
      process.stdout.write(`Venue Console${mode}: http://${address.address}:${address.port}\n`);
    }
  });
} catch (error) {
  process.stderr.write(`${error instanceof Error ? error.message : "启动场馆控制台失败"}\n`);
  process.exitCode = 1;
}
