import { useRef, type RefObject } from 'react';
import { SIDE } from './glsl';
import { JOINTS, swimmer } from './rig';
import { useScene } from './useScene';

export interface Motion { phase: number; playing: boolean; goal: number | null; }
export type Project = (joint: number) => [number, number];

interface Props {
  motion: RefObject<Motion>;
  /** 水面线在画面高度中的位置，0–1 */
  line: number;
  span?: number;
  deep?: number;
  onFrame?: (project: Project, phase: number, width: number, height: number) => void;
}
const CX = -0.42;

/** 半水上半水下的分割画面，可左右拖动换角度 */
export function SplitView({ motion, line, span = 3.5, deep = 0, onFrame }: Props) {
  const joints = useRef(new Float32Array(JOINTS * 3));
  const yaw = useRef({ v: 0.12, goal: 0.12, drag: null as null | { x: number; from: number } });
  const ref = useScene(SIDE, ({ gl, u, scale, width, height, time, dt }) => {
    const m = motion.current;
    if (m.goal !== null) {
      const d = ((m.goal - m.phase + 1.5) % 1) - 0.5;
      m.phase += dt ? d * Math.min(1, dt * 5) : d;
      if (Math.abs(d) < 0.002) m.goal = null;
    } else if (m.playing) m.phase += dt * 0.4;
    m.phase = ((m.phase % 1) + 1) % 1;
    const y = yaw.current;
    y.v += (y.goal - y.v) * Math.min(1, (dt || 1) * 7);
    const a = y.v + 0.05 * Math.sin(time * 0.35);
    const unit = Math.min(width / span, height * 0.62);
    swimmer(m.phase, joints.current);
    gl.uniform3fv(u('uJ[0]'), joints.current);
    gl.uniform1f(u('uUnit'), unit * scale);
    gl.uniform1f(u('uLine'), height * line * scale);
    gl.uniform1f(u('uYaw'), a);
    gl.uniform1f(u('uCx'), CX);
    gl.uniform1f(u('uDeep'), deep);
    onFrame?.((j) => {
      const [x, yy, z] = joints.current.subarray(j * 3, j * 3 + 3);
      return [width / 2 + ((x - CX) * Math.cos(a) - z * Math.sin(a)) * unit, height * line - yy * unit];
    }, m.phase, width, height);
  });
  const clamp = (v: number) => Math.max(-0.95, Math.min(0.95, v));
  return (
    <canvas
      ref={ref}
      className="scene grab"
      aria-label="自由泳动作示意，可左右拖动换角度"
      role="img"
      onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); yaw.current.drag = { x: e.clientX, from: yaw.current.goal }; }}
      onPointerMove={(e) => { const d = yaw.current.drag; if (d) yaw.current.goal = clamp(d.from + (e.clientX - d.x) / 320); }}
      onPointerUp={() => { yaw.current.drag = null; }}
      onPointerCancel={() => { yaw.current.drag = null; }}
    />
  );
}
