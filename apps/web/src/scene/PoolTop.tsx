import { useRef } from 'react';
import { TOP } from './glsl';
import { JOINTS, swimmer } from './rig';
import { useScene } from './useScene';

export interface Swimmer { key: string; x: number; swimming: boolean; present: boolean; hot: boolean; }
const LW = 1.42;

/** 俯视泳池。x 是 0–1 的进度，两端各留出 padL / padR 像素。 */
export function PoolTop({ lanes, padL, padR }: { lanes: Swimmer[]; padL: number; padR: number }) {
  const joints = useRef(new Float32Array(6 * JOINTS * 3));
  const info = useRef(new Float32Array(24));
  const eased = useRef(new Map<string, number>());
  const ref = useScene(TOP, ({ gl, u, scale, width, height, time, dt }) => {
    const unit = height / lanes.length;
    lanes.forEach((l, i) => {
      const goal = padL + l.x * Math.max(width - padL - padR, 0);
      const was = eased.current.get(l.key) ?? goal;
      const px = was + (goal - was) * Math.min(1, dt * 2.5);
      eased.current.set(l.key, px);
      const x = (px / unit) * LW;
      swimmer(l.swimming ? time * 0.62 + i * 0.37 : 0.93 + i * 0.03, joints.current, i * JOINTS * 3, x, (i + 0.5) * LW);
      info.current.set([x, l.present ? 1 : 0, l.swimming ? 1 : 0, l.hot ? 1 : 0], i * 4);
    });
    gl.uniform3fv(u('uJ[0]'), joints.current);
    gl.uniform4fv(u('uL[0]'), info.current);
    gl.uniform1i(u('uN'), lanes.length);
    gl.uniform1f(u('uUnit'), unit * scale);
  });
  return <canvas ref={ref} className="scene" aria-hidden="true" />;
}
