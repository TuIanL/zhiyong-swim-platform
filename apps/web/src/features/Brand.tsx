import type { Role } from '../main';

export const Mark = () => (
  <span className="mark">
    <svg viewBox="0 0 36 24" width="36" height="24" aria-hidden="true">
      <path d="M1 8c5.7-7 11.3-7 17 0s11.3 7 17 0M1 18c5.7-7 11.3-7 17 0s11.3 7 17 0" fill="none" stroke="currentColor" strokeWidth="4" strokeLinecap="round" />
    </svg>
    智泳云枢
  </span>
);

/** 演示用身份切换（WEB-M09），正式版删除 */
export const RoleSwitch = ({ role, swap }: { role: Role; swap: (r: Role) => void }) => (
  <div className="roles" role="group" aria-label="演示身份">
    {(['coach', 'athlete'] as const).map((r) => (
      <button key={r} type="button" aria-pressed={r === role} onClick={() => swap(r)}>{r === 'coach' ? '教练' : '学员'}</button>
    ))}
  </div>
);
