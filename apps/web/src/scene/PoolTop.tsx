import { useRef } from 'react';
import { MAX_CAPS, TOP } from './glsl';
import { useScene } from './useScene';

/** x、y 为泳帽中心的 CSS 像素位置 */
export interface CapSpot { key: string; x: number; y: number; wake: boolean; }
const LW = 1.42;

/** 俯视泳池：只画水、泳道绳和尾流；泳帽本身是页面元素，由 place 每帧摆放。 */
export function PoolTop({ caps, lanes, radius, place }: { caps: CapSpot[]; lanes: number; radius: number; place: (key: string, x: number, y: number) => void }) {
  const at = useRef(new Map<string, { x: number; y: number }>());
  const data = useRef(new Float32Array(MAX_CAPS * 4));
  const ref = useScene(TOP, ({ gl, u, scale, height, time, dt }) => {
    const unit = height / lanes, k = LW / unit;
    const ease = dt ? Math.min(1, dt * 3.2) : 1;
    caps.slice(0, MAX_CAPS).forEach((c, i) => {
      const p = at.current.get(c.key) ?? { x: c.x, y: c.y };
      const vx = (c.x - p.x) * ease;
      p.x += vx; p.y += (c.y - p.y) * ease;
      at.current.set(c.key, p);
      const bob = Math.sin(time * 1.3 + i * 1.9) * 2;
      place(c.key, p.x, p.y + bob);
      // 换位置时也带出尾流
      const wake = Math.max(c.wake ? 1 : 0, Math.min(1, (vx / Math.max(dt, 0.001)) / 130));
      data.current.set([p.x * k, (p.y + bob) * k, wake, radius * k], i * 4);
    });
    gl.uniform4fv(u('uS[0]'), data.current);
    gl.uniform1i(u('uC'), Math.min(caps.length, MAX_CAPS));
    gl.uniform1i(u('uN'), lanes);
    gl.uniform1f(u('uUnit'), unit * scale);
  });
  return <canvas ref={ref} className="scene" aria-hidden="true" />;
}
