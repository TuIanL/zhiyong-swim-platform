import json, copy, sys
from pathlib import Path
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
C=Path(sys.argv[1]); OUT=Path(sys.argv[2])
schemas={p.name.removesuffix('.schema.json'):json.loads(p.read_text()) for p in C.glob('*.schema.json')}
reg=Registry().with_resources((s['$id'],Resource.from_contents(s)) for s in schemas.values())
V={k:Draft202012Validator(s,registry=reg,format_checker=Draft202012Validator.FORMAT_CHECKER) for k,s in schemas.items()}
ex=lambda n: json.loads((C/'examples/valid'/n).read_text())
pu=ex('input-snapshot--personal-upload.json'); vs=ex('input-snapshot--venue-single-media.json')
mm=ex('input-snapshot--declared-multi-media.json')
res=ex('result--mock-success.json'); ev=ex('event--01-state-changed.json'); task=ex('task--succeeded.json')
sub=ex('submit-request--mock.json'); tq=ex('task--queued.json'); tf=ex('task--failed-quality-gate-blocked.json')
probes=[]
def P(name,kind,doc,expect_reject=True): probes.append((name,kind,doc,expect_reject))
d=copy.deepcopy(pu); d['source']['device_id']=vs['source']['device_id']; P('P01 个人来源带 device_id','input-snapshot',d)
d=copy.deepcopy(pu); d['source']['site_id']=vs['source']['site_id']; P('P02 个人来源带 site_id','input-snapshot',d)
d=copy.deepcopy(pu); d['extensions']={'zhiyong.venue':{'site_id':vs['source']['site_id'],'device_id':vs['source']['device_id']}}; P('P03 个人来源经 extensions 夹带 site_id/device_id','input-snapshot',d)
d=copy.deepcopy(res); d['storage_path']='/var/data/x.mp4'; P('P04 result 顶层 storage_path 字段','result',d)
d=copy.deepcopy(res); m=[x for x in d['metrics'] if x['availability']=='available'][0]; m['value']='https://bucket.example.com/x.mp4?sig=abc'; P('P05 available 指标 value 为 URL 字符串','result',d)
d=copy.deepcopy(res); m=[x for x in d['metrics'] if x['availability']=='available'][0]; m['value']='/srv/storage/videos/a.mp4'; P('P06 available 指标 value 为本地路径','result',d)
d=copy.deepcopy(res); m=[x for x in d['metrics'] if x['availability']=='available'][0]; m['unit']='https://evil.example/u'; P('P07 指标 unit 为 URL','result',d)
d=copy.deepcopy(res); d['extensions']={'zhiyong.debug':{'storage_path':'/var/x','url':'https://x/y'}}; P('P08 result.extensions 藏 storage_path/URL','result',d)
d=copy.deepcopy(res); m=[x for x in d['metrics'] if x['availability']=='available'][0]; m['value']=None; P('P09 available 指标 value=null','result',d)
d=copy.deepcopy(res); d['version_manifest']['provenance']['kind']='engine'; P('P10 mock.synthetic 结果 provenance=engine（仅 Schema）','result',d)
d=copy.deepcopy(res); d['version_manifest']['engine_build']='engine/1.0.0'; P('P11 mock 结果 engine_build 无 mock 前缀（仅 Schema）','result',d)
d=copy.deepcopy(ev); d['sequence']=0; P('P12 事件 sequence=0','event',d)
d=copy.deepcopy(vs); d['source']['kind']='mobile_capture'; P('P13 未知 source.kind','input-snapshot',d)
d=copy.deepcopy(vs); d['extensions']={'debug':1}; P('P14 extensions 非命名空间键','input-snapshot',d)
d=copy.deepcopy(vs); d['extensions']={'Zhiyong.Venue':1}; P('P15 extensions 大写键','input-snapshot',d)
d=copy.deepcopy(vs); d['extensions']={'zhiyong.venue':{'a':1}}; P('P16 extensions 合法命名空间键（应接受）','input-snapshot',d,False)
d=copy.deepcopy(vs); d['media'][0]['url']='https://x'; P('P17 media 项带 url','input-snapshot',d)
d=copy.deepcopy(vs); d['media'][0]['media_ref_kind']='s3_object'; P('P18 未登记 media_ref_kind','input-snapshot',d)
d=copy.deepcopy(mm); d['media_alignment']={'status':'single_media'}; P('P19 多媒体 status=single_media','input-snapshot',d)
d=copy.deepcopy(mm); d['media_alignment']={'status':'unaligned'}; 
for x in d['media']: x.pop('view_label',None)
P('P20 多媒体 unaligned 无 view_label（应接受）','input-snapshot',d,False)
d=copy.deepcopy(vs); d['media_alignment']={'status':'unaligned'}; P('P21 单媒体 status=unaligned','input-snapshot',d)
d=copy.deepcopy(mm); d['media'][1]['media_ref_id']=d['media'][0]['media_ref_id']; P('P22 多媒体重复 media_ref_id','input-snapshot',d)
d=copy.deepcopy(mm); d['media'][1]['view_label']=d['media'][0]['view_label']; d['media'][1]['role']=d['media'][0]['role']; P('P23 多媒体 role+view_label 完全重复','input-snapshot',d)
d=copy.deepcopy(res); d['diagnostics'][0]['confidence']=1.5; P('P24 诊断 confidence=1.5','result',d)
d=copy.deepcopy(res); d['diagnostics'][0]['severity']='high'; P('P25 诊断 severity 未登记值','result',d)
d=copy.deepcopy(res); d['diagnostics'][0].pop('review_state'); P('P26 诊断缺 review_state','result',d)
d=copy.deepcopy(res); low=[x for x in d['diagnostics'] if x['review_state']=='needs_review']
if low: low[0]['review_state']='auto_confirmed'
P('P27 低置信诊断标 auto_confirmed（仅 Schema）','result',d)
d=copy.deepcopy(res); d['quality_gate']['status']='blocked'; P('P28 质量门禁 blocked 且含 available 指标','result',d)
d=copy.deepcopy(res); d['version_manifest'].pop('provenance'); P('P29 manifest 缺 provenance','result',d)
d=copy.deepcopy(res); d['version_manifest']['provenance']={'kind':'synthetic'}; P('P30 provenance.kind 未登记','result',d)
d=copy.deepcopy(res); d['version_manifest']['models']=[{'name':'m','version':'1'}]; P('P31 model 缺 sha256','result',d)
d=copy.deepcopy(task); d['state']='succeeded'; d['error']={'code':'engine_error','message':'x','retryable':False}; P('P32 succeeded 任务带 error','task',d)
d=copy.deepcopy(tf); d['error']['code']='disk_full'; P('P33 未登记错误码','task',d)
d=copy.deepcopy(tf); d['error']['message']='failed reading /var/data/u123/video.mp4'; P('P34 error.message 含路径','task',d)
d=copy.deepcopy(task); d['latest_run']['state']='failed'; d['latest_run']['error']={'code':'engine_error','message':'x','retryable':True}; P('P35 succeeded 任务 latest_run=failed','task',d)
d=copy.deepcopy(tq); d['latest_run']=copy.deepcopy(task['latest_run']); P('P36 queued 任务带 succeeded run','task',d)
d=copy.deepcopy(task); d['rerun_of_task_id']=d['analysis_task_id']; P('P37 rerun_of_task_id 指向自身（仅 Schema）','task',d)
d=copy.deepcopy(ev); d['type']='progress'; d.pop('state',None); P('P38 progress 事件缺 progress','event',d)
d=copy.deepcopy(ev); d['contract_version']=2; P('P39 contract_version=2','event',d)
d=copy.deepcopy(ev); d.pop('contract'); P('P40 缺 contract','event',d)
d=copy.deepcopy(sub); d['analysis_profile']={'profile_id':'swim.freestyle','profile_version':1}; P('P41 未登记 Profile（仅 Schema）','submit-request',d)
d=copy.deepcopy(sub); d['parameters']={'stroke':'freestyle'}; P('P42 mock Profile 带业务参数（仅 Schema）','submit-request',d)
d=copy.deepcopy(sub); d['stroke']='freestyle'; P('P43 提交核心字段夹带 stroke','submit-request',d)
d=copy.deepcopy(res); d['evidence'][0]['frame_b64']='AAAA'; P('P44 evidence 带原始帧','result',d)
d=copy.deepcopy(res); e=d['evidence']; tr=[x for x in e if x['kind']=='time_range']
if tr: tr[0]['start_ms'],tr[0]['end_ms']=5000,100
P('P45 time_range start>end','result',d)
d=copy.deepcopy(vs); d['created_at']='2026-12-08T10:00:00+08:00'; P('P46 非 UTC 时间','input-snapshot',d)
d=copy.deepcopy(pu); d['source']['owner_ref']='13800138000'; P('P47 owner_ref 为手机号样字符串','input-snapshot',d)
d=copy.deepcopy(res); d['metrics'].append({'metric_key':'swim.stroke_rate','availability':'available','value':42,'evidence_refs':[]}); P('P48 结果含 Profile 未登记指标键（仅 Schema）','result',d)
rows=[]
for name,kind,doc,er in probes:
    errs=list(V[kind].iter_errors(doc)); rej=bool(errs)
    (OUT/(name.split()[0]+'.json')).write_text(json.dumps(doc,ensure_ascii=False,indent=1))
    ok = rej==er
    rows.append((name,kind,'拒绝' if rej else '接受','拒绝' if er else '接受','OK' if ok else 'GAP', (errs[0].message[:80] if errs else '')))
for r in rows: print(' | '.join(map(str,r)))
