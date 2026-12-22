import { NotImplementedError } from '../client';
import type { ReportData } from '../types';

function prefix(tenantId: string, siteId: string): string {
  return `/tenants/${tenantId}/sites/${siteId}`;
}

/** [MOCK:WEB-M04] ReportData Schema 未落地（PR 2）；字段对齐正式 Schema 后换真实接口。 */
export function getAnalysisReport(
  tenantId: string,
  siteId: string,
  taskId: string,
): Promise<ReportData> {
  throw new NotImplementedError(
    `GET ${prefix(tenantId, siteId)}/analysis-tasks/${taskId}/report`,
    'WEB-M04',
  );
}

/** [MOCK:WEB-M04] 真实实现先抛错。 */
export function publishAnalysisReport(
  tenantId: string,
  siteId: string,
  taskId: string,
): Promise<ReportData> {
  throw new NotImplementedError(
    `POST ${prefix(tenantId, siteId)}/analysis-tasks/${taskId}/report/publish`,
    'WEB-M04',
  );
}

/** [MOCK:WEB-M04] 真实实现先抛错。 */
export function withdrawAnalysisReport(
  tenantId: string,
  siteId: string,
  taskId: string,
): Promise<ReportData> {
  throw new NotImplementedError(
    `POST ${prefix(tenantId, siteId)}/analysis-tasks/${taskId}/report/withdraw`,
    'WEB-M04',
  );
}
