import { useQuery } from '@tanstack/react-query';
import { useRef } from 'react';
import { api, DEMO_CLIP_URL, type VideoAsset } from '@/api';
import { useLocalMedia, useWs } from '@/app/data';
import { SplitView, type Motion } from '@/scene/SplitView';
import { Dialog, Failed, Loading, useRun } from '@/ui/bits';

/** 云端给的短时播放地址；演示地址返回 null */
export function usePlayback(asset: VideoAsset | undefined) {
  const { tenant: t, site: s } = useWs();
  return useQuery({
    queryKey: ['playback', asset?.id], enabled: Boolean(asset), staleTime: 5 * 60_000,
    queryFn: async () => { const u = (await api.getPlaybackUrl(t.id, s.id, asset?.id ?? '')).url; return { src: u === DEMO_CLIP_URL ? null : u }; },
  });
}

export function VideoDialog({ asset, name, close }: { asset: VideoAsset; name: string; close: () => void }) {
  const { tenant: t, site: s } = useWs();
  const q = usePlayback(asset);
  const side = useLocalMedia()[name]?.side;
  const motion = useRef<Motion>({ phase: 0, playing: true, goal: null });
  const { busy, run } = useRun();
  const src = q.data?.src ?? side?.src;
  const save = () => run('dl', async () => { const u = (await api.getDownloadUrl(t.id, s.id, asset.id)).url; if (u === DEMO_CLIP_URL) throw new Error('演示数据没有可以下载的原片'); location.assign(u); });
  return (
    <Dialog title={`${name}的录像`} onClose={close}>
      {q.error ? <Failed error={q.error} retry={() => void q.refetch()} /> : !q.data ? <Loading /> : src
        ? <video className="clip" src={src} controls autoPlay muted playsInline />
        : <div className="clip"><SplitView cap={name[0]} motion={motion} line={0.44} span={3} /></div>}
      <div className="row">{!q.data?.src && <span>{side ? '演示素材，画面里的骨架是识别拟合的结果。' : '演示数据没有真实录像，这里用动作示意代替。'}</span>}<button type="button" className="line" disabled={busy !== null} onClick={() => void save()}>下载原片</button></div>
    </Dialog>
  );
}
