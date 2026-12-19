export const loopbackHost = "127.0.0.1";

export function consolePort(value = "8080"): number {
  const port = Number(value);
  if (!value || value.length > 5 || /[^0-9]/.test(value) || port > 65535) {
    throw new Error("VENUE_CONSOLE_PORT 须为 0 到 65535 的十进制整数");
  }
  return port;
}
