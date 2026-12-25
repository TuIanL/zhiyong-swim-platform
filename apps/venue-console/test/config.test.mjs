import assert from "node:assert/strict";
import { test } from "node:test";
import { consolePort, loopbackHost } from "../dist/config.js";

test("默认地址和端口固定为 IPv4 回环与 8080", () => {
  assert.equal(loopbackHost, "127.0.0.1");
  assert.equal(consolePort(), 8080);
});

test("支持由系统分配端口以及 65535 边界", () => {
  assert.equal(consolePort("0"), 0);
  assert.equal(consolePort("65535"), 65535);
});

test("拒绝空值、非十进制及超出范围的端口", () => {
  for (const value of ["", " 123", "1\n", "-1", "65536", "1.5", "0x10", "1e3"]) {
    assert.throws(() => consolePort(value), /VENUE_CONSOLE_PORT/);
  }
});
