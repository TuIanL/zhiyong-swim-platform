import { useEffect, useRef } from 'react';
import type { Sprite } from '@/app/data';

/** 由本人侧面视频还原的俯视动画。只作展示，不参与任何指标计算。 */
export function Swimmer({ sprite: s, scale, moving }: { sprite: Sprite; scale: number; moving: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const ctx = ref.current?.getContext('2d');
    if (!ctx) return;
    const img = new Image();
    let raf = 0, last = -1;
    const draw = (now: number) => {
      const f = Math.floor((now / 1000) * s.fps * (moving ? 1 : 0)) % s.frames;
      if (f !== last) {
        last = f;
        ctx.clearRect(0, 0, s.width, s.height);
        ctx.drawImage(img, (f % s.columns) * s.width, Math.floor(f / s.columns) * s.height, s.width, s.height, 0, 0, s.width, s.height);
      }
      if (moving && !matchMedia('(prefers-reduced-motion: reduce)').matches) raf = requestAnimationFrame(draw);
    };
    img.onload = () => draw(performance.now());
    img.src = s.src;
    return () => { img.onload = null; cancelAnimationFrame(raf); };
  }, [s, moving]);
  return <canvas ref={ref} className="swimmer" width={s.width} height={s.height} aria-hidden="true" style={{ width: s.width * scale, height: s.height * scale, left: -s.headX * scale, top: -s.headY * scale }} />;
}
