/** 左右肘对照：两段前臂从同一上臂张开，角度按数值画 */
export function Elbows({ l, r, was }: { l: number; r: number; was?: number }) {
  const arm = (deg: number, flip: number) => {
    const a = (deg * Math.PI) / 180;
    const ex = 150 + flip * 62, ey = 62;
    const ux = flip, uy = 0;
    const fx = ux * Math.cos(a), fy = Math.sin(a) + uy;
    return { up: `M${ex + ux * 78} ${ey}L${ex} ${ey}L${ex + fx * 92} ${ey + fy * 92}`, arc: `M${ex + ux * 30} ${ey}A30 30 0 0 ${flip > 0 ? 1 : 0} ${ex + fx * 30} ${ey + fy * 30}` };
  };
  const L = arm(l, -1), R = arm(r, 1);
  return (
    <figure className="elbows">
      <figcaption>左右肘差 {Math.abs(r - l)}°{was !== undefined && `，上次 ${was}°`}</figcaption>
      <svg viewBox="0 0 300 168" role="img" aria-label={`左肘 ${l} 度，右肘 ${r} 度`}>
        <path d={L.up} className="limb l" /><path d={L.arc} className="arc" /><path d={R.up} className="limb r" /><path d={R.arc} className="arc" />
        <text x="38" y="36">左 {l}°</text><text x="262" y="36" textAnchor="end">右 {r}°</text>
      </svg>
    </figure>
  );
}
