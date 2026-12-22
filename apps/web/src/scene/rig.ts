/**
 * 自由泳动作骨架：给定划水周期相位（0–1），算出 18 个关节的位置。
 * 坐标：x 朝前进方向，y 朝上（水面为 0），z 朝泳者右侧；单位近似为米。
 * 这是动作示意，不是任何人的识别结果。
 */
export type V3 = [number, number, number];

export const J = {
  head: 0, neck: 1,
  shR: 2, elR: 3, wrR: 4, haR: 5,
  shL: 6, elL: 7, wrL: 8, haL: 9,
  hipR: 10, knR: 11, anR: 12, toR: 13,
  hipL: 14, knL: 15, anL: 16, toL: 17,
} as const;
export const JOINTS = 18;

const add = (a: V3, b: V3): V3 => [a[0] + b[0], a[1] + b[1], a[2] + b[2]];
const sub = (a: V3, b: V3): V3 => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const mul = (a: V3, k: number): V3 => [a[0] * k, a[1] * k, a[2] * k];
const dot = (a: V3, b: V3) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const len = (a: V3) => Math.hypot(...a);
const norm = (a: V3) => mul(a, 1 / (len(a) || 1));

/** 右手腕相对右肩的轨迹关键点：[相位, 前后, 上下, 外侧] */
const WRIST: [number, number, number, number][] = [
  [0.0, 0.53, -0.05, 0.0],
  [0.14, 0.55, -0.1, 0.02],
  [0.28, 0.42, -0.31, 0.07],
  [0.4, 0.08, -0.45, 0.02],
  [0.51, -0.28, -0.38, 0.04],
  [0.6, -0.5, -0.14, 0.07],
  [0.69, -0.4, 0.07, 0.15],
  [0.8, 0.0, 0.13, 0.3],
  [0.91, 0.4, 0.12, 0.13],
];

function wrist(phase: number): V3 {
  const n = WRIST.length;
  const p = ((phase % 1) + 1) % 1;
  let i = n - 1;
  while (i > 0 && WRIST[i][0] > p) i--;
  const at = (k: number) => WRIST[((k % n) + n) % n];
  const t0 = at(i)[0];
  const t1 = i === n - 1 ? 1 : at(i + 1)[0];
  const t = (p - t0) / (t1 - t0);
  const out: V3 = [0, 0, 0];
  for (let a = 0; a < 3; a++) {
    const [p0, p1, p2, p3] = [at(i - 1), at(i), at(i + 1), at(i + 2)].map((k) => k[a + 1]);
    out[a] = 0.5 * (2 * p1 + (p2 - p0) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (3 * p1 - p0 - 3 * p2 + p3) * t ** 3);
  }
  return out;
}

/** 两段骨骼的反向求解，pole 决定肘部朝向 */
function bend(root: V3, target: V3, l1: number, l2: number, pole: V3): [V3, V3] {
  let d = sub(target, root);
  const L = Math.min(len(d), (l1 + l2) * 0.995);
  d = norm(d);
  const a = (l1 * l1 - l2 * l2 + L * L) / (2 * L);
  const h = Math.sqrt(Math.max(l1 * l1 - a * a, 0));
  const side = norm(sub(pole, mul(d, dot(pole, d))));
  return [add(root, add(mul(d, a), mul(side, h))), add(root, mul(d, L))];
}

const roll = (v: V3, a: number): V3 => [v[0], v[1] * Math.cos(a) + v[2] * Math.sin(a), v[2] * Math.cos(a) - v[1] * Math.sin(a)];

export function swimmer(phase: number, out = new Float32Array(JOINTS * 3), at = 0, dx = 0, dz = 0): Float32Array {
  const TAU = Math.PI * 2;
  const r = -0.62 * Math.cos(TAU * (phase - 0.16)); // 右臂前伸时右肩下沉
  const base: V3 = [0, -0.1, 0];
  const put = (i: number, v: V3) => out.set([v[0] + dx, v[1], v[2] + dz], at + i * 3);

  put(J.head, add(base, roll([0.235, -0.005, 0], r * 0.3)));
  put(J.neck, add(base, [0.08, 0.0, 0]));
  for (const s of [1, -1] as const) {
    const ph = s === 1 ? phase : phase + 0.5;
    const sh = add(base, roll([0.02, 0.0, 0.185 * s], r));
    const w = wrist(ph);
    const pole: V3 = [0.05, 0.85, 0.55 * s];
    const [el, wr] = bend(sh, add(sh, [w[0], w[1], w[2] * s]), 0.3, 0.27, pole);
    const fore = norm(sub(wr, el));
    const p = ((ph % 1) + 1) % 1;
    const flick = p > 0.62 && p < 0.92 ? -0.35 : 0;
    const ha = add(wr, mul(norm(add(fore, [0, flick, 0])), 0.15));
    const [S, E, W, H] = s === 1 ? [J.shR, J.elR, J.wrR, J.haR] : [J.shL, J.elL, J.wrL, J.haL];
    put(S, sh); put(E, el); put(W, wr); put(H, ha);

    const k = TAU * 3 * phase + (s === 1 ? 0 : Math.PI);
    const hip = add(base, add([-0.53, -0.015, 0], roll([0, 0, 0.095 * s], r * 0.55)));
    const thigh = -0.1 + 0.15 * Math.sin(k);
    const knee = add(hip, [-0.43 * Math.cos(thigh), 0.43 * Math.sin(thigh), 0]);
    const shin = thigh + 0.05 + 0.22 * Math.max(0, Math.sin(k + 1.1));
    const ankle = add(knee, [-0.42 * Math.cos(shin), 0.42 * Math.sin(shin), 0]);
    const foot = shin + 0.02 - 0.2 * Math.cos(k + 0.6);
    const toe = add(ankle, [-0.2 * Math.cos(foot), 0.2 * Math.sin(foot), 0]);
    const [A, B, C, D] = s === 1 ? [J.hipR, J.knR, J.anR, J.toR] : [J.hipL, J.knL, J.anL, J.toL];
    put(A, hip); put(B, knee); put(C, ankle); put(D, toe);
  }
  return out;
}

/** 右臂所处阶段 */
export const PHASES = [
  { name: '入水前伸', from: 0 },
  { name: '抱水', from: 0.2 },
  { name: '推水', from: 0.4 },
  { name: '出水移臂', from: 0.62 },
] as const;
export const phaseIndex = (p: number) => PHASES.findLastIndex((x) => p >= x.from);
