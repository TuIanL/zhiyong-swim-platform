import { useMemo, useRef, type RefObject } from 'react';
import { SIDE } from './glsl';
import { J, JOINTS, swimmer } from './rig';
import { useScene } from './useScene';

export interface Motion { phase: number; playing: boolean; goal: number | null; }
export type Project = (joint: number) => [number, number];

interface Props {
  motion: RefObject<Motion>;
  /** 水面线在画面高度中的位置，0–1 */
  line: number;
  /** 泳帽上的字 */
  cap: string;
  span?: number;
  deep?: number;
  onFrame?: (project: Project, phase: number, width: number, height: number) => void;
}
const CX = -0.42;
const BONES: [number, number, 'l' | 'r' | 'c'][] = [
  [J.hipL, J.knL, 'l'], [J.knL, J.anL, 'l'], [J.anL, J.toL, 'l'],
  [J.shL, J.elL, 'l'], [J.elL, J.wrL, 'l'], [J.wrL, J.haL, 'l'],
  [J.neck, J.shL, 'c'], [J.shL, J.hipL, 'c'], [J.hipL, J.hipR, 'c'], [J.shR, J.hipR, 'c'], [J.neck, J.shR, 'c'], [J.neck, J.head, 'c'],
  [J.hipR, J.knR, 'r'], [J.knR, J.anR, 'r'], [J.anR, J.toR, 'r'],
  [J.shR, J.elR, 'r'], [J.elR, J.wrR, 'r'], [J.wrR, J.haR, 'r'],
];
const STEPS = 72;
const TAIL = 20;

/** 半水上半水下的画面，骨架和手的划水轨迹画在上面；可左右拖动换角度 */
export function SplitView({ motion, line, cap, span = 3.5, deep = 0, onFrame }: Props) {
  const joints = useRef(new Float32Array(JOINTS * 3));
  const yaw = useRef({ v: 0.12, goal: 0.12, drag: null as null | { x: number; from: number } });
  const bones = useRef<(SVGGElement | null)[]>([]);
  const trails = useRef<(SVGPolylineElement | null)[]>([]);
  const comets = useRef<(SVGPolylineElement | null)[]>([]);
  const head = useRef<SVGGElement>(null);
  const cycle = useMemo(() => Array.from({ length: STEPS + 1 }, (_, i) => swimmer(i / STEPS)), []);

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

    const from = (src: Float32Array): Project => (j) => {
      const x = src[j * 3], yy = src[j * 3 + 1], z = src[j * 3 + 2];
      return [width / 2 + ((x - CX) * Math.cos(a) - z * Math.sin(a)) * unit, height * line - yy * unit];
    };
    const project = from(joints.current);
    BONES.forEach(([p, q], i) => {
      const [x1, y1] = project(p), [x2, y2] = project(q);
      for (const l of bones.current[i]?.children ?? []) {
        l.setAttribute('x1', x1.toFixed(1)); l.setAttribute('y1', y1.toFixed(1));
        l.setAttribute('x2', x2.toFixed(1)); l.setAttribute('y2', y2.toFixed(1));
      }
    });
    const [hx, hy] = project(J.head);
    head.current?.setAttribute('transform', `translate(${hx.toFixed(1)} ${hy.toFixed(1)}) scale(${(unit / 400).toFixed(3)})`);
    const now = Math.floor(m.phase * STEPS);
    [J.haL, J.haR].forEach((j, i) => {
      const pts = cycle.map((c) => from(c)(j).map((v) => v.toFixed(1)).join());
      trails.current[i]?.setAttribute('points', pts.join(' '));
      const tail = Array.from({ length: TAIL }, (_, n) => pts[(now - TAIL + 1 + n + STEPS) % STEPS]);
      comets.current[i]?.setAttribute('points', [...tail, project(j).map((v) => v.toFixed(1)).join()].join(' '));
    });
    onFrame?.(project, m.phase, width, height);
  });

  const clamp = (v: number) => Math.max(-0.95, Math.min(0.95, v));
  return (
    <>
      <canvas
        ref={ref} className="scene grab" role="img" aria-label="自由泳动作骨架示意，可左右拖动换角度"
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); yaw.current.drag = { x: e.clientX, from: yaw.current.goal }; }}
        onPointerMove={(e) => { const d = yaw.current.drag; if (d) yaw.current.goal = clamp(d.from + (e.clientX - d.x) / 320); }}
        onPointerUp={() => { yaw.current.drag = null; }}
        onPointerCancel={() => { yaw.current.drag = null; }}
      />
      <svg className="bones" aria-hidden="true">
        {['l', 'r'].map((c, i) => <polyline key={c} className={`trail ${c}`} ref={(e) => { trails.current[i] = e; }} />)}
        {['l', 'r'].map((c, i) => <polyline key={c} className={`comet ${c}`} ref={(e) => { comets.current[i] = e; }} />)}
        {BONES.map(([p, q, c], i) => <g key={`${p}-${q}`} className={c} ref={(e) => { bones.current[i] = e; }}><line className="edge" /><line /></g>)}
        <g ref={head}><circle className="cap-side" r="37" /><text y="13" textAnchor="middle">{cap}</text></g>
      </svg>
    </>
  );
}
