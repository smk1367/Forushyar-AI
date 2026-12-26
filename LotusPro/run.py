import os,sys,subprocess as sp,hashlib,json,re,fcntl
from pathlib import Path
from patch import patch
H=Path(__file__).resolve().parent
P=Path.home()/'for/Forushyar-AI-7000'
os.chdir(P)
sys.path.insert(0,str(P/'LotusPanel'))
import setup as lp
D=lp.D
F=D/'pro-v1'
def require(v,msg):
    if not v:sys.exit('STOP: '+msg)
def generate():
    require((D/'installed').read_text().strip()==hashlib.sha256(Path('cloud-phone/gateway.py').read_bytes()).hexdigest(),'Base gateway changed')
    page=(D/'ai_center.html').read_text()
    require(page.count('<main>')==1 and 'id="ep"' in page,'Unknown dashboard')
    old=(D/'engines.py').read_text()
    require(old.strip()==(H/'engines.py').read_text().strip(),'API version mismatch')
    out={'gateway.py':patch((D/'gateway.py').read_text()),'engines.py':old+'\n'+(H/'extra.py').read_text(),'ai_center.html':page.replace('<main>','<main>'+(H/'studio.html').read_text())}
    compile(out['engines.py'],'engines.py','exec')
    return out
def test(service,root):
    v=lp.inspect(service)
    require(v['State']['Running'] and v['Config']['Labels'].get('com.docker.compose.project')==lp.project,'Unexpected service '+service)
    lp.pinned(v)
    mounts={m['Destination']:m['Source'] for m in v['Mounts']}
    require(mounts.get('/lotus-profile')==str(D/'state'),'Voice must already be connected to panel')
    if service=='voice':require(mounts.get('/app/gateway.py')==str(root/'gateway.py'),'Unexpected gateway')
    else:require(mounts.get('/app/app/api/engines300.py')==str(root/'engines.py'),'Unexpected API')
    return v
def idle():
    s=lp.docker('exec',lp.cname('sip'),'asterisk','-rx','core show channels count')
    require(re.search(r'(?m)^\s*0 active channels?\s*$',s),'Busy or unknown call state')
def main(action):
    require(action in ('check','install','undo'),'check | install | undo')
    require(os.getuid()!=0,'Run as smk')
    sp.run(['sudo','-v'],check=True)
    lock=(D/'lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    undo=action=='undo'
    root=F if undo else D
    v=test('voice',root)
    api=test('api',root)
    sip=lp.inspect('sip')
    require(sip['HostConfig']['NetworkMode']!='container:'+v['Id'],'Shared SIP network')
    base=['panel.json','phone.json']
    new=base+['pro-v1/pro.json']
    if not undo:
        require(not F.is_symlink(),'Unsafe path')
        out=generate()
        if action=='check':
            print('Compatible. No containers changed.');return
        F.mkdir(mode=0o700,exist_ok=True)
        feed=F/'feed'
        feed.mkdir(exist_ok=True)
        uid=lp.docker('exec',lp.cname('voice'),'id','-u')
        require(not feed.is_symlink() and not F.is_symlink(),'Invalid directory')
        require(uid.isdigit() and uid!='0','Voice user unknown')
        sp.run(['sudo','chown',uid,str(feed)],check=True)
        sp.run(['sudo','chmod','755',str(feed)],check=True)
        for k,s in out.items():lp.write(F/k,s)
        mounts={'api':{'volumes':[str(F/'engines.py')+':/app/app/api/engines300.py:ro',str(F/'ai_center.html')+':/app/app/static/ai_center.html:ro',str(feed)+':/lotus-feed:ro']},'voice':{'volumes':[str(F/'gateway.py')+':/app/gateway.py:ro',str(feed)+':/lotus-feed:rw']}}
        lp.write(F/'pro.json',json.dumps({'services':mounts}))
    dest,prev=(base,new) if undo else (new,base)
    lp.docker(*lp.base,*sum((['-f',str(D/f)] for f in dest),[]),'--profile','phone','config','--quiet')
    idle()
    if not undo:
        lp.docker('run','--rm','--network','none','--read-only','--cap-drop','ALL','--user',uid,
                  '-v',str(F/'gateway.py')+':/probe.py:ro','-v',str(feed)+':/lotus-feed:rw',
                  '--entrypoint','python',v['Image'],'-c',"""compile(open('/probe.py').read(), 'gateway.py','exec')
from pathlib import Path
p=Path('/lotus-feed/source.json')
p.write_text('{}')
p.unlink()""")
    try:
        lp.up(dest,'api')
        if not undo:lp.docker('exec',lp.cname('api'),'python','-c','from app.api.engines300 import Studio; Studio()')
        idle()
    except BaseException:
        lp.up(prev,'api')
        raise
    try:
        lp.up(dest,'voice')
        test('voice',D if undo else F)
        if not undo:
            lp.docker('exec',lp.cname('api'),'python','-c',"""from app.api.engines300 import FEED,json
d=json.loads((FEED/'source.json').read_text())
assert d['effective']
print('Price rows:',len(d['rows']),'Wait:',d['wait'],'VAD:',d['vad'])""")
    except BaseException:
        print('Restoring previous version')
        try:lp.up(prev,'voice')
        finally:lp.up(prev,'api')
        raise
    print('OK:',action,'/ai-center')
if __name__=='__main__':main(sys.argv[1] if len(sys.argv)>1 else 'check')
