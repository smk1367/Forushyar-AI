import os,sys,json,time,fcntl,hashlib,importlib.util
from pathlib import Path
src=Path(__file__).resolve().parent
trio=Path.cwd()/'Trio300'
def require(ok,msg):
    if not ok:raise SystemExit('STOP: '+msg)
def sub(s,a,b):
    require(s.count(a)==1,'Unknown Trio300 version near '+a[:42])
    return s.replace(a,b)
def panel(code,page):
    require('haaniye' not in code.lower().split('class triochoice')[-1] and 'value="haaniye"' not in page,'Already patched')
    code=sub(code,'mode: _TriLiteral["gpt","groq"','mode: _TriLiteral["gpt","groq","haaniye"')
    code=sub(code,'available=dict(gpt=oa,groq=groq','available=dict(gpt=oa,haaniye=oa,groq=groq')
    marker='<label><input name="triomode" type="radio" value="groq">'
    require(page.count(marker)==1,'Trio300 panel missing')
    pos=page.index('</label>',page.index(marker))+8
    page=page[:pos]+"""
<label><input name="triomode" type="radio" value="haaniye"> هانیه | استعلام قیمت<small>OpenAI Realtime Mini با صدای محلی هانیه · فهرست ثابت آزمایشی · فقط ۴۴۴ به ۳۰۰</small></label>"""+page[pos:]
    page=sub(page,"const names={gpt:'GPT-Live',groq:'Groq'","const names={haaniye:'هانیه | استعلام قیمت',gpt:'GPT-Live',groq:'Groq'")
    return code,page

def runtime(run,bridge):
    run=sub(run,'def run():','from contextlib import ExitStack\nfrom price_link import worker\n\ndef run():\n    with ExitStack() as stack:\n        execute(stack)\n\ndef execute(stack):')
    run=sub(run,"if bits[0]!=SIP and", "if bits[0]=='lotus-single300' or bits[0].startswith('lotus-haaniye-'):check(False,'Other 300 test active')\n        if bits[0]!=SIP and")
    run=sub(run,'    started=False',"""    saved_mode=docker('exec',API,'python','-c',"import json;print(json.load(open('/lotus-profile/trio300.json'))['mode'])")
    if key:
        try:
            link=stack.enter_context(worker(key,pbx,docker,label))
        except (SystemExit,Exception) as error:
            if saved_mode=='haaniye':raise
            print('Haaniye unavailable this run:',type(error).__name__)
        else:
            cmd[cmd.index('--entrypoint'):cmd.index('--entrypoint')]=['-v',link+':/price:ro']
    else:
        check(saved_mode!='haaniye','Missing OpenAI key')
    started=False""")
    bridge=sub(bridge,'if mode not in ("gpt","groq"','if mode not in ("haaniye","gpt","groq"')
    bridge=sub(bridge,'        print("CALL 300",mode)','''        print("CALL 300",mode)
        if mode=="haaniye":
            if not settings["key"]:raise RuntimeError("Missing OpenAI key")
            from price_link import relay
            return await relay(reader,writer)''')
    return run,bridge

def digest(data):
    return None if data is None else hashlib.sha256(data).hexdigest()
def read(paths):
    return [p.read_bytes() if p.exists() else None for p in paths]
def write(paths,data):
    for p,b in zip(paths,data):
        if b is None:p.unlink(missing_ok=True)
        else:p.write_bytes(b)
def apply(paths,before,after,restart):
    try:
        write(paths,after)
        restart(True)
    except BaseException:
        write(paths,before)
        restart(True)
        raise
from contextlib import contextmanager
import subprocess as sp,select
# Independent helper shares the panel UID and state mount across API restart.
GUARD = r"""
import os,json,fcntl,sys,stat
from pathlib import Path
folder=Path('/lotus-profile')
fd=os.open(folder/'trio300.lock',os.O_WRONLY|os.O_APPEND|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600)
if not stat.S_ISREG(os.fstat(fd).st_mode):raise RuntimeError('Invalid panel lock')
fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
state=folder/'trio300.json'
if state.is_symlink():raise RuntimeError('Bad profile')
mode=json.loads(state.read_text())['mode'] if state.exists() else 'unset'
print('LOCKED '+mode,flush=True)
sys.stdin.buffer.read(1)
"""
@contextmanager
def panel_guard(folder,image):
    require(folder.is_dir() and not folder.is_symlink(),'Unexpected state directory')
    cmd=['sudo','-n','docker','run','--rm','--pull=never','-i','--network','none',
         '--read-only','--cap-drop=ALL','--security-opt=no-new-privileges',
         '-v',str(folder)+':/lotus-profile:rw','--entrypoint','python',image,'-IBuc',GUARD]
    with sp.Popen(cmd,stdin=sp.PIPE,stdout=sp.PIPE,start_new_session=False) as proc:
        try:
            require(select.select([proc.stdout],[],[],15)[0],'Panel lock timed out')
            line=proc.stdout.readline().decode().strip()
            require(line.startswith('LOCKED ') and proc.poll() is None,'Panel busy or lock unavailable. No files replaced')
            yield line[7:]
        finally:
            proc.stdin.close()
            try:proc.wait(timeout=10)
            except sp.TimeoutExpired:print('Check Docker helper cleanup')

def main(action):
    require(action in ('check','install','undo'),'check | install | undo')
    require(os.geteuid()!=0,'Run without sudo, after sudo -v')
    require((trio/'install.py').is_file() and Path('compose.cloud.yml').is_file(),'Run from project containing Trio300/install.py')
    sys.path.insert(0,str(trio))
    import install as old
    from run import API,NAME,SIP,VOICE,info,idle,docker
    lock=open(trio/'.lock','a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    root=Path.home()/'.local/share/lotus-panel-7000'
    backup=root/'haaniye300-backup'
    api=info(API)
    require(api.get('State',{}).get('Running'),'API 7000 stopped')
    mounts={m['Destination']:Path(m['Source']) for m in api['Mounts']}
    require(mounts.get('/lotus-profile')==root/'state','Unexpected state mount')
    paths=[mounts.get('/app/app/api/engines300.py'),mounts.get('/app/app/static/ai_center.html')]
    require(all(p and p.is_file() and root.resolve() in p.resolve().parents for p in paths),'Unknown panel')
    paths.extend(trio/p for p in ('run.py','bridge.py','price_link.py','price_worker.py'))
    require(all(not p.is_symlink() and (not p.exists() or os.access(p,os.W_OK)) for p in paths),'Check file permissions')
    before=read(paths)
    if action=='undo':
        require((backup/'manifest').exists(),'No backup')
        m=json.loads((backup/'manifest').read_text())
        require(m['paths']==list(map(str,paths)) and m['installed']==list(map(digest,before)),'Files changed. Backup preserved')
        after=read([backup/str(i) for i in range(len(paths))])
        require(m['original']==list(map(digest,after)),'Backup mismatch')
    else:
        require(not backup.exists() and before[-2:]==[None,None],'Existing installation or backup')
        code,page,run,bridge=[v.decode() for v in before[:4]]
        a,b=panel(code,page)
        r,h=runtime(run,bridge)
        after=[v.encode() for v in (a,b,r,h)]+read([src/'price_link.py',src/'price_worker.py'])
        for i in (0,2,3,4,5):compile(after[i],str(paths[i]),'exec')
        sys.path.insert(0,str(src))
        from price_link import preflight
        cache=preflight()
        docker('run','--rm','--network','none','--pull=never','--user',f'{os.getuid()}:{os.getgid()}','-v',str(cache)+':/models:ro','-v',str(src)+':/patch:ro','-w','/patch','lotus-single300:v1','python3','-Bc',"import sys; sys.path.insert(0,'/models/rtws15');from websockets.asyncio.client import connect; import price_worker as w; w.models()")
        print('Panel, bridge and Haaniye audio OK')
        if action=='check':return
    require(not info(NAME) and not info('lotus-live300-test') and not info('lotus-single300') and not info(VOICE).get('State',{}).get('Running'),'Stop phone tests first')
    require(not info(SIP).get('State',{}).get('Running') or idle(),'SIP busy')
    with panel_guard(root/'state',api['Image']) as saved_mode:
        require(read(paths)==before,'Files changed during check')
        if action=='undo':
            require(saved_mode!='haaniye','Save GPT or Groq before undo')
        else:
            backup.mkdir(mode=0o700)
            write([backup/str(i) for i in range(len(paths))],before)
            (backup/'manifest').write_text(json.dumps(dict(paths=list(map(str,paths)),original=list(map(digest,before)),installed=list(map(digest,after)))))
        try:apply(paths,before,after,old.restart)
        finally:
            if (action=='undo' and read(paths)==after) or (action=='install' and read(paths)==before):
                backup.rename(root/('haaniye-archive-'+str(time.time_ns())))
    print('Haaniye installed, refresh /ai-center' if action=='install' else 'Previous files restored')
if __name__=='__main__':main(sys.argv[1] if len(sys.argv)==2 else '')
