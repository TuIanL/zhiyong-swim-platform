export const DEMO_PASSWORD = 'Demo@Swim2027';

export interface DemoAccount { role: 'admin' | 'coach' | 'athlete'; roleLabel: string; name: string; email: string; password: string; }

/** WEB-M09：仅 mock 模式在登录页展示的演示账号。 */
export const DEMO_ACCOUNTS: readonly DemoAccount[] = [
  { role: 'coach', roleLabel: '教练', name: '周予安', email: 'coach@zhiyong.demo', password: DEMO_PASSWORD },
  { role: 'athlete', roleLabel: '学员', name: '林知夏', email: 'athlete@zhiyong.demo', password: DEMO_PASSWORD },
  { role: 'admin', roleLabel: '管理员', name: '沈岚', email: 'admin@zhiyong.demo', password: DEMO_PASSWORD },
];
