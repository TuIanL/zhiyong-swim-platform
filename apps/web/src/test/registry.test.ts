import { readFileSync } from 'node:fs';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { MOCK_REGISTRY } from '@/mocks/registry';

const mocksMdPath = path.resolve(process.cwd(), 'MOCKS.md');

describe('Mock 登记表与 MOCKS.md 一致性', () => {
  const markdown = readFileSync(mocksMdPath, 'utf8');
  const rows = markdown
    .split('\n')
    .filter((line) => /^\|\s*WEB-M\d+\s*\|/.test(line));

  it('MOCKS.md 每一行都能解析为 WEB-Mxx 登记项', () => {
    expect(rows.length).toBeGreaterThan(0);
    for (const row of rows) {
      const cells = row
        .split('|')
        .slice(1, -1)
        .map((cell) => cell.trim());
      expect(cells).toHaveLength(6);
      expect(cells[0]).toMatch(/^WEB-M\d{2}$/);
    }
  });

  it('ID 集合、数量与顺序完全一致，无重复', () => {
    const markdownIds = rows.map((row) => row.split('|')[1]?.trim());
    const registryIds = MOCK_REGISTRY.map((item) => item.id);
    expect(new Set(markdownIds).size).toBe(markdownIds.length);
    expect(new Set(registryIds).size).toBe(registryIds.length);
    expect(markdownIds).toEqual(registryIds);
  });

  it('每个登记项都包含内容、原因、替换方案、退出条件与负责人，并与 MOCKS.md 文本一致', () => {
    for (const item of MOCK_REGISTRY) {
      expect(item.title.trim().length).toBeGreaterThan(0);
      expect(item.scope.trim().length).toBeGreaterThan(0);
      expect(item.reason.trim().length).toBeGreaterThan(0);
      expect(item.replacement.trim().length).toBeGreaterThan(0);
      expect(item.exitCriteria.trim().length).toBeGreaterThan(0);
      expect(item.owner.trim().length).toBeGreaterThan(0);

      const row = rows.find((line) => line.startsWith(`| ${item.id} |`));
      expect(row, `MOCKS.md 缺少 ${item.id}`).toBeTruthy();
      expect(row).toContain(item.title);
      expect(row).toContain(item.reason);
      expect(row).toContain(item.replacement);
      expect(row).toContain(item.exitCriteria);
      expect(row).toContain(item.owner);
    }
  });
});
