import fcntl
import getpass
import json
import os
import re
import signal
import subprocess as sp
import sys
import time
import uuid
from pathlib import Path

HERE=Path(__file__).resolve().parent
PROJECT='forushyar-cloud-7000'
SIP=PROJECT+'-sip-1'
API=PROJECT+'-api-1'
VOICE=PROJECT+'-voice-1'
NAME='lotus-trio300'


def check(ok,why):
    if not ok:
        raise SystemExit('STOP: '+why)


def docker(*args,optional=False):
    r=sp.run(['sudo','-n','docker',*args],capture_output=True,text=True,timeout=20)
    if r.returncode and optional:
        return ''
    check(not r.returncode,'docker '+args[0]+' failed: '+args[1][:45])
    return r.stdout.strip()


def info(name):
    s=docker('inspect',name,optional=True)
    return json.loads(s)[0] if s else {}


def pbx(cmd):
    return docker('exec',SIP,'asterisk','-rx',cmd,optional=True)


def route(dial):
    blocks=re.split(r"(?m)(?=^[ \t]*'[^'\n]+'\s*=>|^\[ Context)",dial)
    routes=[b for b in blocks if re.search(r'AudioSocket\([^\n]*(?:127\.0\.0\.1|localhost):9073\b',b,re.I)]
    return bool(routes) and all(re.match(r"\s*'300'\s*=>",b) for b in routes)


def idle():
    return re.search(r'(?m)^\s*0 active channels\b',pbx('core show channels count'))


from contextlib import ExitStack
from price_link import worker

def run():
    with ExitStack() as stack:
        execute(stack)

def execute(stack):
    check(os.geteuid()!=0,'Run as smk, after sudo -v')
    check(Path('compose.cloud.yml').exists() and Path('cloud-phone/gateway.py').exists(),'Run in Forushyar-AI-7000')
    lock=open(HERE/'.lock','w')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    api,sip=info(API),info(SIP)
    for obj,name in [(api,API),(sip,SIP)]:
        check(obj and obj['Config']['Labels'].get('com.docker.compose.project')==PROJECT,'Missing '+name)
    check(api['State']['Running'],'API stopped')
    check(sip['HostConfig']['NetworkMode']=='host','SIP not host network')
    check(not info(NAME),'Test already present')
    running=docker('ps','--format','{{.Names}} {{.Label "com.docker.compose.service"}}')
    for line in running.splitlines():
        bits=line.split()
        if bits[0]=='lotus-single300' or bits[0].startswith('lotus-haaniye-'):check(False,'Other 300 test active')
        if bits[0]!=SIP and (bits[0]==VOICE or bits[-1] in ('sip','voice') or 'asterisk' in bits[0].lower()):
            check(False,'Conflicting service '+bits[0]+'. Check current calls before stopping it.')
    check(sp.run(['systemctl','is-active','--quiet','forushyar-realtime-managed.service']).returncode!=0,'Managed voice active')
    check(not sp.check_output(['ss','-H','-ltn','sport = :9073']).strip(),'AudioSocket 9073 busy')
    was_on=sip['State']['Running']
    if was_on:
        check(idle() and route(pbx('dialplan show')),'PBX busy or route not 300 -> 9073')
    else:
        script=Path('cloud-phone/sip-entrypoint.sh').read_text()
        check('300' in script and 'AudioSocket' in script and '9073' in script+str(sip['Config']['Env']),'Cannot verify SIP snapshot for 300')
    nets=list(api['NetworkSettings']['Networks'])
    check(PROJECT+'_default' in nets,'Expected project network missing')
    env=dict(s.split('=',1) for s in api['Config']['Env'] if '=' in s)
    secret=Path.home()/'.local/share/lotus-panel-7000/secret/key'
    state=next((m['Source'] for m in api['Mounts'] if m['Destination']=='/lotus-profile'),None)
    check(state and Path(state,'trio300.json').exists(),'Install dashboard and save the mode first')
    groq=env.get('GROQ_API_KEY','').strip()
    key=secret.read_text().strip() if secret.is_file() else ''
    key=key or env.get('OPENAI_API_KEY','')
    check(key or groq,'Missing provider keys')
    payload=json.dumps(dict(db=env['DATABASE_URL'],redis=env['REDIS_URL'],key=key,groq=groq))
    label=uuid.uuid4().hex
    cmd=['sudo','-n','docker','run','--rm','-i','--name',NAME,'--label','lotus.test='+label,
         '--network',PROJECT+'_default','-p','127.0.0.1:9073:9073','--read-only','--tmpfs','/tmp:rw,noexec,nosuid,size=1m','--cap-drop','ALL',
         '--security-opt','no-new-privileges','-v',state+':/lotus-profile:ro','-v',str(HERE)+':/live:ro','-w','/live',
         '--entrypoint','python',api['Image'],'-Bu','/live/bridge.py']
    saved_mode=docker('exec',API,'python','-c',"import json;print(json.load(open('/lotus-profile/trio300.json'))['mode'])")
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
    started=False
    proc=sp.Popen(cmd,stdin=sp.PIPE,text=True)
    try:
        proc.stdin.write(payload+'\n')
        proc.stdin.close()
        for _ in range(45):
            check(proc.poll() is None,'Bridge stopped before registration')
            if 'BRIDGE READY' in docker('logs',NAME,optional=True):
                break
            time.sleep(1)
        else:
            raise SystemExit('STOP: bridge startup timeout')
        if not was_on:
            docker('start',SIP)
            started=True
        for _ in range(30):
            check(proc.poll() is None,'Bridge stopped')
            if route(pbx('dialplan show')) and re.search(r'\bRegistered\b',pbx('pjsip show registrations')):
                break
            time.sleep(1)
        else:
            raise SystemExit('STOP: route or registration not confirmed')
        docker('exec',NAME,'python','-c',"open('/tmp/armed','w').close()")
        print('READY 300 - CALL NOW (10 min test window, 180 seconds per call)',flush=True)
        proc.wait(timeout=830)
    finally:
        if started:
            for _ in range(10):
                if idle():
                    break
                time.sleep(.5)
            if idle():
                docker('stop','-t','5',SIP)
                print('SIP restored to stopped')
            elif info(SIP).get('State',{}).get('Running'):
                print('WARNING: SIP still running; check active calls')
        obj=info(NAME)
        if obj and obj['Config']['Labels'].get('lotus.test')==label:
            docker('rm','-f',NAME,optional=True)
        print('Test finished')


if __name__=='__main__':
    signal.signal(signal.SIGTERM,lambda *_:sys.exit(1))
    try:
        run()
    except KeyboardInterrupt:
        print('Cancelled')
