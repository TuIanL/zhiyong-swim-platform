import re,sys,subprocess
from pathlib import Path
root=Path(sys.argv[1])
files=subprocess.run(['git','-C',str(root),'diff','--name-only','origin/main...HEAD'],capture_output=True,text=True).stdout.split()
def anchors(p):
    t=p.read_text(encoding='utf-8'); a=set(re.findall(r'<a name="([^"]+)"',t))
    for h in re.findall(r'^#+\s+(.*)$',t,re.M):
        s=h.strip().lower(); s=re.sub(r'[^\w一-鿿\- ]','',s); s=s.replace(' ','-'); a.add(s)
    return a
n=0;bad=0
for f in files:
    if not f.endswith('.md'): continue
    p=root/f
    for m in re.finditer(r'\]\(([^)\s]+)\)',p.read_text(encoding='utf-8')):
        u=m.group(1)
        if re.match(r'[a-z]+:',u): continue
        n+=1
        path,_,anc=u.partition('#')
        tgt=(p.parent/path).resolve() if path else p
        if not tgt.exists(): print('MISSING',f,u); bad+=1; continue
        if anc and tgt.is_file() and tgt.suffix=='.md' and anc not in anchors(tgt): print('ANCHOR?',f,u); bad+=1
print('links',n,'bad',bad)
