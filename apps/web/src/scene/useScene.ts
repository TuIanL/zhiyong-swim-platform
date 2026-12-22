import { useEffect, useRef } from 'react';
import { VERT } from './glsl';

export interface Frame {
  gl: WebGL2RenderingContext;
  u: (name: string) => WebGLUniformLocation | null;
  /** 画布像素 / CSS 像素 */
  scale: number;
  width: number;
  height: number;
  time: number;
  dt: number;
}

const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

function setup(gl: WebGL2RenderingContext, fragment: string): WebGLProgram | null {
  const prog = gl.createProgram();
  for (const [type, src] of [[gl.VERTEX_SHADER, VERT], [gl.FRAGMENT_SHADER, fragment]] as const) {
    const s = gl.createShader(type);
    if (!s) return null;
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) console.error(gl.getShaderInfoLog(s));
    gl.attachShader(prog, s);
  }
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) return null;
  gl.useProgram(prog);
  gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
  gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
  const loc = gl.getAttribLocation(prog, 'p');
  gl.enableVertexAttribArray(loc);
  gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  return prog;
}

/** 全屏着色器画布：离开视口就停，掉帧就自动降分辨率；没有 WebGL2 时画布留空，由 CSS 底色兜底，人的位置照常更新。 */
export function useScene(fragment: string, draw: (f: Frame) => void) {
  const ref = useRef<HTMLCanvasElement>(null);
  const cb = useRef(draw);
  useEffect(() => { cb.current = draw; });

  useEffect(() => {
    const cv = ref.current;
    if (!cv) return;
    const real = cv.getContext('webgl2', { antialias: false, alpha: true, powerPreference: 'high-performance' });
    const prog = real && setup(real, fragment);
    // 画不了水也要继续逐帧：人的位置和骨架都由 draw 摆放
    const gl = real && prog ? real : (new Proxy({}, { get: () => () => null }) as WebGL2RenderingContext);

    const cache = new Map<string, WebGLUniformLocation | null>();
    const u = (n: string) => {
      if (!cache.has(n)) cache.set(n, prog && gl.getUniformLocation(prog, n));
      return cache.get(n) ?? null;
    };
    let scale = Math.min(devicePixelRatio, 1.5), raf = 0, last = 0, time = 3, slow = 0, seen = true;
    const frame = (now: number) => {
      raf = requestAnimationFrame(frame);
      const width = cv.clientWidth, height = cv.clientHeight;
      if (!seen || document.hidden || !width || !height) { last = 0; return; }
      const gap = last ? (now - last) / 1000 : 0;
      last = now;
      if (gap > 0.03 && ++slow > 24 && scale > 0.55) { scale *= 0.8; slow = 0; }
      const dt = still() ? 0 : Math.min(gap, 0.06);
      time += dt;
      const w = Math.round(width * scale), h = Math.round(height * scale);
      if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
      gl.viewport(0, 0, w, h);
      gl.uniform2f(u('uRes'), w, h);
      gl.uniform1f(u('uT'), time);
      cb.current({ gl, u, scale, width, height, time, dt });
      gl.drawArrays(gl.TRIANGLES, 0, 3);
    };
    const io = new IntersectionObserver(([e]) => { seen = e.isIntersecting; });
    io.observe(cv);
    raf = requestAnimationFrame(frame);
    return () => { cancelAnimationFrame(raf); io.disconnect(); if (prog) gl.deleteProgram(prog); };
  }, [fragment]);
  return ref;
}
