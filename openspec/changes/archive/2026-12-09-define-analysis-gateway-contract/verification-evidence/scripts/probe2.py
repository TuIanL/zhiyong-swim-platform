import json,copy,sys
from pathlib import Path
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
C=Path(sys.argv[1])
S={p.name.removesuffix('.schema.json'):json.loads(p.read_text()) for p in C.glob('*.schema.json')}
R=Registry().with_resources((s['$id'],Resource.from_contents(s)) for s in S.values())
V=lambda k:Draft202012Validator(S[k],registry=R,format_checker=Draft202012Validator.FORMAT_CHECKER)
pu=json.loads((C/'examples/valid/input-snapshot--personal-upload.json').read_text())
d=copy.deepcopy(pu); d['media'][0]['media_ref_kind']='edge_local_file'
print('P49 个人来源媒体 edge_local_file:', '拒绝' if list(V('input-snapshot').iter_errors(d)) else '接受')
json.dump(d,open('/tmp/verify-probes/P49.json','w'))
e={"contract":"analysis-gateway","contract_version":1,"code":"validation_failed","message":"bad","retryable":False}
print('P50 顶层错误文档最小合法:', '拒绝' if list(V('common').iter_errors(e)) else '接受')
e2=dict(e,contract_version=2,code="unsupported_contract_version")
print('P51 错误文档 contract_version=2:', '拒绝' if list(V('common').iter_errors(e2)) else '接受')
