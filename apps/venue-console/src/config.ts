export const loopbackHost = "127.0.0.1";

function configuredPort(value: string, name: string, minimum: number): number {
  const port = Number(value);
  if (!value || value.length > 5 || /[^0-9]/.test(value) || port < minimum || port > 65535) {
    throw new Error(`${name} 须为 ${minimum} 到 65535 的十进制整数`);
  }
  return port;
}

export function consolePort(value = "8080"): number {
  return configuredPort(value, "VENUE_CONSOLE_PORT", 0);
}

export function edgePort(value: string | undefined): number | undefined {
  return value === undefined ? undefined : configuredPort(value, "VENUE_CONSOLE_EDGE_PORT", 1);
}
