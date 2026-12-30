import urllib.error,os,sys,time,subprocess as sp,signal,re,getpass,json,urllib.request,ipaddress,socket,shutil
if __file__=="/lab/h.py" or __name__!="__main__":import audioop
from pathlib import Path
D=Path('/tmp/one')
def valid(ip,caller,port,pw):
    addr=ipaddress.IPv4Address(ip)
    if not any(addr in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')): raise ValueError('Use private PBX IPv4')
    if not re.fullmatch('[0-9]{2,8}',caller) or caller=='300': raise ValueError('Invalid calling extension')
    if not 1<=port<=65535 or not re.fullmatch(r'[A-Za-z0-9!@#$%^&*_+=.?/-]{1,128}',pw): raise ValueError('Unsupported SIP port or password characters')
def conf(ip,local,port,caller,pw,agi):
    valid(ip,caller,port,pw)
    return {'asterisk.conf':f'''[directories]
astetcdir => {D}
astmoddir => {module_dir()}
astvarlibdir => /var/lib/asterisk
astdbdir => {D}
astkeydir => /var/lib/asterisk/keys
astdatadir => /usr/share/asterisk
astagidir => /usr/share/asterisk/agi-bin
astspooldir => {D}
astrundir => {D}
astlogdir => {D}
astsbindir => /usr/sbin
[options]
nocolor=yes
''','modules.conf':'''[modules]
autoload=yes
noload => chan_sip.so
noload => chan_iax2.so
noload => chan_skinny.so
noload => chan_mgcp.so
noload => chan_unistim.so
noload => chan_ooh323.so
noload => res_snmp.so
noload => res_pjsip_registrar.so
''','logger.conf':'[logfiles]\nconsole => error\n','manager.conf':'[general]\nenabled=no\n','http.conf':'[general]\nenabled=no\n','rtp.conf':'[general]\nrtpstart=28400\nrtpend=28409\nstrictrtp=yes\n',
'pjsip.conf':f'''[udp300]
type=transport
protocol=udp
bind={local}:15062
[cred]
type=auth
auth_type=userpass
username=300
password={pw}
[lab300]
type=registration
transport=udp300
outbound_auth=cred
server_uri=sip:{ip}:{port}
client_uri=sip:300@{ip}:{port}
contact_user=300
expiration=120
retry_interval=15
max_retries=2
[pbx]
type=endpoint
transport=udp300
context=only300
identify_by=ip
disallow=all
allow=alaw,ulaw
direct_media=no
rtp_symmetric=yes
force_rport=yes
rewrite_contact=yes
[origin]
type=identify
endpoint=pbx
match={ip}/32
''','extensions.conf':f'''[general]
static=yes
writeprotect=yes
[only300]
exten => 300,1,GotoIf($["${{CALLERID(num)}}"="{caller}"]?allowed:reject)
 same => n(allowed),Set(GROUP()=lab300)
 same => n,GotoIf($[${{GROUP_COUNT(lab300)}} > 1]?reject)
 same => n,Set(TIMEOUT(absolute)=180)
 same => n,Answer()
 same => n,AudioSocket({token},127.0.0.1:{agi})
 same => n(reject),Hangup()
'''}
def convert(samples,rate):
    return audioop.ratecv(samples,2,1,rate,8000,None)[0]
def models():
    global tts,hello,np
    import numpy as np
    import sherpa_onnx as sh
    directory=Path('/models/haaniye-path').read_text().strip()
    m=sh.OfflineTtsVitsModelConfig(model=directory+'/fa-haaniye_low.onnx',tokens=directory+'/tokens.txt',data_dir=directory+'/espeak-ng-data')
    cfg=sh.OfflineTtsConfig(model=sh.OfflineTtsModelConfig(vits=m,num_threads=2,provider='cpu'),max_num_sentences=1)
    if not cfg.validate():raise RuntimeError('Invalid Haaniye config')
    tts=sh.OfflineTts(cfg)
    hello=synth('سلام، برای تست قیمت لوتوس، وزن هر برگ رو بفرمایین')
    if not hello:raise RuntimeError('Empty Haaniye output')
import asyncio as aio, uuid, struct, base64
token=uuid.uuid4()
model='gpt-realtime-mini'
# Prices per sheet, in toman. No guessed or nearest weight.
PRICES={460:(9,195000),570:(13,220000),660:(13,225000),760:(13,240000),
        820:(13,245000),840:(13,248000),860:(13,253000),880:(13,255000),
        1000:(13,280000),1120:(13,325000),1150:(13,330000)}
RATE=300000
instructions="""تو فقط تشخیص‌دهنده گفتار فارسی مشتری رابیتس لوتوس هستی. پیام‌های خروجی تو فرمان داخلی هستند که برنامه تبدیل به گفتار می‌کند. فقط یک فرمان لاتین بدون توضیح یا نشانه بده. مبلغ تولید نکن. 
PRICE grams columns برای استعلام روشن وزن هر برگ یا اصلاح آن. دو عدد با رقم انگلیسی، ستون نامشخص صفر. وزن را دقیق حتی خارج از لیست برگردان، نه نزدیک‌ترین. نهصد و نود گرمی صد برگ یعنی PRICE 990 0. سیزده ستون هشتصد و هشتاد پونصد برگ یعنی PRICE 880 13. یک کیلویی هزار گرم، یک کیلو و صد و بیست برابر 1120 و یک کیلو و صد و پنجاه برابر 1150. تعداد برگ هرگز وزن نیست. عدد تنها در پاسخ به سؤال وزن یعنی گرم مگر واحد دیگری گفته شده باشد. اگر دو وزن یا صدای مبهم شنیدی ASK. اگر فقط تعداد برگ شنیدی ASK. سلام تنها HELLO. تکرار قیمت قبلی REPEAT. درخواست تأیید وزن احتمالی CHECK grams columns. پاسخ مثبت YES و منفی NO. آخرین اصلاح مشتری اولویت دارد. پرسش دیگر OTHER. هرگز اطلاعات فروش یا قیمت حدس نزن.
Your only output is one ASCII command. Never write Persian prose. The application speaks for you. If unsure about 880 grams output CHECK 880 0. If the caller confirms, output YES. If the caller asks the price of 880 grams output PRICE 880 0. For unclear speech output ASK."""
def words(n):
    units='صفر یک دو سه چهار پنج شش هفت هشت نه ده یازده دوازده سیزده چهارده پانزده شانزده هفده هجده نوزده'.split()
    if n<20:return units[n]
    if n<100:a,b=divmod(n,10); head='صفر ده بیست سی چهل پنجاه شصت هفتاد هشتاد نود'.split()[a]
    elif n<1000:a,b=divmod(n,100); head='صفر صد دویست سیصد چهارصد پانصد ششصد هفتصد هشتصد نهصد'.split()[a]
    else:a,b=divmod(n,1000); head=('' if a==1 else words(a)+' ')+'هزار'
    return head+(' و '+words(b) if b else '')
def normalize(cmd,pending):
    s=' '.join(cmd.upper().translate(str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك','01234567890123456789یک')).replace('\u200c',' ').split()).strip(' .!؟،؛')
    if pending and s in ('بله','آره','اره','درسته','تایید','تأیید','بله درسته','بله، درسته','همینه'):return 'YES'
    if s in ('نه','خیر','اشتباهه'):return 'NO'
    if re.fullmatch(r'(?:PRICE|CHECK) [0-9]{1,4} [0-9]{1,2}',s) or s in ('ASK','YES','NO','OTHER','REPEAT','HELLO'):return s
    # Free text is only a candidate, never a quote or a confirmation.
    match=re.search(r'(?<![\d.,٫٬])([0-9]{3,4})\s*گرم(?:ی|یه|ه)?(?!\w)',s)
    if match and len(re.findall(r'\d+',s))==1 and not re.search(r'کیلو|تومان|ریال|ستون|\bیا\b|\bنه\b|نیست|اشتباه|نمی|[۰-۹0-9]گرم\s*برگ',s):
        g=int(match[1])
        if g in PRICES:return f'CHECK {g} 0'
    return 'ASK'


class Sales:
    def __init__(self):
        self.last=self.pending=None
    def answer(self,cmd):
        cmd=normalize(cmd,self.pending)
        ask='لطفاً وزن هر برگ رو به گرم، دوباره بفرمایین.'
        prior=self.pending
        self.pending=None
        if cmd=='REPEAT':
            self.pending=prior
            return prior[2] if prior else self.last or ask
        if cmd=='HELLO':return 'سلام، قیمت چه وزنی رو می‌خواین.'
        if cmd=='OTHER':return 'فعلاً فقط قیمت هر برگ رابیتس رو می‌تونم بگم.'
        self.last=None
        if cmd=='YES' and prior:g,c=prior[:2]
        else:
            m=re.fullmatch(r'(PRICE|CHECK) (\d{1,4}) (\d{1,2})',cmd)
            if not m:return ask
            g,c=map(int,m.groups()[1:])
            if g<1:return ask
            if m[1]=='CHECK':
                q='منظورتون '+words(g)+' گرمیه.'
                self.pending=(g,c,q)
                return q
        if g not in PRICES:return 'برای '+words(g)+' گرم در لیست آزمایشی قیمت ندارم. وزن دیگه‌ای مد نظرتونه.'
        cols,p=PRICES[g]
        if c and c!=cols:
            q='این وزن فقط با '+words(cols)+' ستون توی لیست هست. قیمتش رو بگم.'
            self.pending=(g,cols,q)
            return q
        self.last=f'رابیتس {words(cols)} ستون {words(g)} گرمی، هر برگ {words(p)} تومنه.'
        print(f'QUOTE {cols} columns | {g} g | {p:,} toman/sheet')
        return self.last
def dollars(u):
    i=u.get('input_token_details') or {}
    o=u.get('output_token_details') or {}
    cache=i.get('cached_tokens_details') or {}
    if 'audio_tokens' not in i or 'text_tokens' not in i:return None
    a,t=i['audio_tokens'],i['text_tokens']
    ca,ct=cache.get('audio_tokens',0),cache.get('text_tokens',0)
    if i.get('cached_tokens',0)!=ca+ct:return None
    return ((a-ca)*10+ca*.30+(t-ct)*.60+ct*.06+o.get('audio_tokens',0)*20+o.get('text_tokens',u.get('output_tokens',0))*2.40)/1e6
class Meter:
    def __init__(self):
        self.total=0;self.missing=0;self.seen=set()
    def bill(self,r):
        if r['id'] in self.seen:return
        self.seen.add(r['id'])
        cost=dollars(r.get('usage') or {})
        if cost is None:self.missing+=1
        else:self.total+=cost
        print(f'API EST {self.total:.7f} USD | {self.total*RATE:.1f} toman | incomplete={self.missing}')
meter=Meter()
def synth(text):
    text=re.sub(r'[!?؟!؛:،…*#]+',' ',text).strip()
    if not text:return b''
    x=tts.generate(text,sid=0,speed=1.0)
    return convert((np.clip(x.samples,-1,1)*32767).astype('<i2').tobytes(),x.sample_rate)
async def packet(reader):
    k,n=struct.unpack('!BH',await reader.readexactly(3))
    if n>8192:raise RuntimeError('Invalid AudioSocket length')
    return k,await reader.readexactly(n)
class Line:
    def __init__(self):
        self.gen=0
        self.sales=Sales()
        self.buf=bytearray()
        self.jobs=aio.Queue()
        self.active=None
        self.text=''
        self.item=None
        self.stop=None
        self.first=False
        self.busy=False
        self.talking=False
        self.pause=0
    def cut(self):
        self.gen+=1
        self.buf.clear()
        self.active=None
        self.text=''
        self.busy=False
        self.pause=0
        self.first=False
        while not self.jobs.empty():self.jobs.get_nowait()
    def flush(self):
        if self.text.strip():
            print('Intent:',repr(self.text.strip()[:60]))
            self.text=self.sales.answer(self.text)
            print('Haaniye:',self.text)
            self.jobs.put_nowait((self.gen,self.text.strip()))
        self.text=''
    async def voice(self):
        while True:
            g,t=await self.jobs.get()
            if g!=self.gen:continue
            self.busy=True
            pcm=await aio.to_thread(synth,t)
            self.busy=False
            if g==self.gen and pcm:
                self.buf.extend(pcm)
                if self.stop and not self.first:
                    print('VAD end -> first PCM %.2fs'%(time.monotonic()-self.stop))
                    self.first=True
    async def events(self,ws):
        async for message in ws:
            e=json.loads(message)
            k=e['type']
            if k=='error':
                err=e['error']
                if err.get('code')=='item_not_found':continue
                raise RuntimeError('Realtime: '+str(err.get('code'))+' '+str(err.get('param')))
            if k=='input_audio_buffer.speech_started':
                self.talking=True
                if self.buf or self.active or self.busy or not self.jobs.empty():
                    print('BARGE-IN: stop playback')
                    if self.item:
                        await ws.send(json.dumps(dict(type='conversation.item.delete',item_id=self.item)))
                self.item=None
                self.cut()
            elif k=='input_audio_buffer.speech_stopped':
                self.talking=False
                self.stop=time.monotonic()
                print('VAD end')
            elif k=='response.created' and not self.talking:
                self.active=e['response']['id']
                self.text=''
                self.first=False
            elif k=='response.output_item.added' and e.get('response_id')==self.active and self.active:
                self.item=e['item']['id']
            elif k=='response.output_text.delta' and self.active and e.get('response_id')==self.active:
                self.text+=e['delta']
            elif k=='response.done':
                r=e['response']
                meter.bill(r)
                if r['status']=='failed':raise RuntimeError('Realtime response failed: '+str(r.get('status_details'))[:120])
                if r['id']==self.active:
                    if r['status']=='completed':
                        if not self.text.strip():self.text='ASK'
                        self.flush()
                    else:self.cut()
                    self.active=None
                    print('Realtime usage:',r.get('usage'))
    async def receive(self,reader,q):
        loud=0
        while True:
            k,b=await packet(reader)
            if k==0:return
            if k==255:raise RuntimeError('AudioSocket error')
            if k!=16 or not b:continue
            if len(b)%2:raise RuntimeError('Bad PCM')
            # Pause locally on sustained incoming speech. Server VAD confirms or resumes.
            loud=loud+len(b) if audioop.rms(b,2)>550 else 0
            if self.buf and loud>=1600:self.pause=time.monotonic()+0.28
            q.put_nowait(audioop.lin2ulaw(b,2))
    async def play(self,writer):
        tick=time.monotonic()
        while True:
            now=time.monotonic()
            n=0 if self.talking or now<self.pause else min(320,len(self.buf))
            b=bytes(self.buf[:n]).ljust(320,b'\0')
            del self.buf[:n]
            writer.write(struct.pack('!BH',16,320)+b)
            await writer.drain()
            tick=max(tick+0.020,time.monotonic())
            await aio.sleep(max(0,tick-time.monotonic()))
    async def send(self,ws,q):
        while True:
            b=await q.get()
            while not q.empty() and len(b)<800:b+=q.get_nowait()
            await ws.send(json.dumps(dict(type='input_audio_buffer.append',audio=base64.b64encode(b).decode())))
    async def wire(self,key,q):
        sys.path.insert(0,'/models/rtws15')
        from websockets.asyncio.client import connect
        async with connect('wss://api.openai.com/v1/realtime?model='+model,additional_headers={'Authorization':'Bearer '+key},open_timeout=9,close_timeout=1,compression=None) as ws:
            vad=dict(type='server_vad',threshold=0.55,prefix_padding_ms=300,silence_duration_ms=590,create_response=True,interrupt_response=True)
            cfg=dict(type='realtime',instructions=instructions,output_modalities=['text'],max_output_tokens=48,audio={'input':{'format':{'type':'audio/pcmu'},'turn_detection':vad}})
            await ws.send(json.dumps(dict(type='session.update',session=cfg)))
            while True:
                e=json.loads(await aio.wait_for(ws.recv(),8))
                if e['type']=='error':raise RuntimeError(str(e['error'].get('message'))[:145])
                if e['type']=='session.updated':break
            print('REALTIME CONNECTED | Haaniye | duplex')
            await race(self.send(ws,q),self.events(ws))
async def race(*jobs):
    tasks=[aio.create_task(j) for j in jobs]
    try:
        done,_=await aio.wait(tasks,return_when=aio.FIRST_COMPLETED)
        for t in done:t.result()
    finally:
        for t in tasks:t.cancel()
        await aio.gather(*tasks,return_exceptions=True)
async def bridge(conn,key):
    conn.setblocking(False)
    reader,writer=await aio.open_connection(sock=conn)
    try:
        if await aio.wait_for(packet(reader),3)!=(1,token.bytes):raise RuntimeError('Unexpected AudioSocket ID')
        line=Line()
        line.buf.extend(hello)
        q=aio.Queue(maxsize=600)
        await aio.wait_for(race(line.receive(reader,q),line.play(writer),line.voice(),line.wire(key,q)),180)
    except aio.IncompleteReadError:pass
    finally:
        writer.close()
def main():
    os.umask(0o077)
    D.mkdir()
    models()
    ip,port,caller='192.168.10.10',5060,'444'
    pw=Path('/lab/sip-pass').read_text().strip()
    valid(ip,caller,port,pw)
    key=getpass.getpass('OpenAI API key: ').strip()
    if not key:raise ValueError('Missing API key')
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as sock:
        sock.connect((ip,port))
        local=sock.getsockname()[0]
    with socket.socket() as server:
        server.bind(('127.0.0.1',0))
        server.listen(1)
        for file in ('sorcery.conf','codecs.conf','pjproject.conf','indications.conf','features.conf','ari.conf','acl.conf','stasis.conf'):
            src=Path('/lab/defaults')/file
            if src.is_file():shutil.copy(src,D/file)
        for name,value in conf(ip,local,port,caller,pw,server.getsockname()[1]).items():
            (D/name).write_text(value)
        cli=['/usr/sbin/asterisk','-C',str(D/'asterisk.conf')]
        proc=sp.Popen(cli+['-f','-n'],stdout=sp.DEVNULL)
        try:
            for i in range(45):
                if proc.poll() is not None:raise RuntimeError('Asterisk startup failed')
                time.sleep(1)
                r=sp.run(cli+['-rx','pjsip show registrations'],capture_output=True,text=True,timeout=4)
                if re.search(r'lab300/.*\bRegistered\b',r.stdout):break
            else:raise RuntimeError('SIP registration failed. Check PBX, port, account and network.')
            check=sp.run(cli+['-rx','module show like app_audiosocket.so'],capture_output=True,text=True,timeout=4)
            if 'app_audiosocket.so' not in check.stdout or 'Running' not in check.stdout:raise RuntimeError('Asterisk AudioSocket not loaded')
            print('READY. Call 300 from',caller,'within 120 seconds. Ctrl+C to stop.')
            server.settimeout(120)
            conn,_=server.accept()
            started=time.monotonic()
            try:
                with conn:aio.run(bridge(conn,key))
            finally:
                dt=time.monotonic()-started
                print(f'Call {dt:.1f}s | reported API est USD {meter.total:.7f} | {meter.total*RATE:.1f} toman | incomplete={meter.missing}')
        finally:
            if proc.poll() is None:
                sp.run(cli+['-rx','core stop now'],stdout=sp.DEVNULL,stderr=sp.DEVNULL,timeout=4)
                try:proc.wait(4)
                except sp.TimeoutExpired:proc.terminate()
def module_dir():
    for p in list(Path('/usr/lib').glob('*/asterisk/modules'))+[Path('/usr/lib/asterisk/modules')]:
        if (p/'chan_pjsip.so').is_file():return str(p)
    raise RuntimeError('No readable PJSIP module')
def prepare():
    from huggingface_hub import snapshot_download
    p=Path(snapshot_download('csukuangfj/vits-mimic3-fa-haaniye_low',allow_patterns=['fa-haaniye_low.onnx','tokens.txt','espeak-ng-data/*'],max_workers=4))
    for f in ['fa-haaniye_low.onnx','tokens.txt','espeak-ng-data/phondata']:
        if not (p/f).is_file():raise RuntimeError('Missing '+f)
    Path('/models/haaniye-path').write_text(str(p))
    print('Haaniye ready')

def launch():
    args=sys.argv[1:]
    if args not in ([],['--reset-sip']):sys.exit('Run without arguments')
    if os.getuid()==0:sys.exit('Run as your regular login, without sudo')
    os.umask(0o077)
    cfg=Path.home()/'.config'/'single300-haaniye'
    cfg.mkdir(mode=0o700,parents=True,exist_ok=True)
    secret=cfg/'sip-pass'
    if args==['--reset-sip']:
        secret.unlink(missing_ok=True)
        print('SIP password removed')
        return
    cache=Path.home()/'.cache'/'lotus-single300-v1'
    cache.mkdir(parents=True,exist_ok=True)
    image='lotus-single300:v1'
    docker=['sudo','docker']
    sp.run(['sudo','-v'],check=True)
    def check():
        active=sp.check_output(docker+['ps','--format','{{.Names}}'],text=True).splitlines()
        if any(re.match(r'^(forushyar-cloud-7000-(voice|sip)-[0-9]+|lotus-single300)$',n) for n in active):sys.exit('Phone already active')
        free=int(re.search(r'MemAvailable:\s+(\d+)',Path('/proc/meminfo').read_text())[1])
        if free < 1350000:sys.exit('Low available RAM')
    check()
    sp.run(docker+['image','inspect',image],stdout=sp.DEVNULL,check=True)
    src=Path(__file__).resolve()
    base=docker+['run','--rm','--pull=never','--cpus=3','--memory=2400m','--memory-swap=2700m','--pids-limit=180','--cap-drop=ALL','--security-opt=no-new-privileges','--user',f'{os.getuid()}:{os.getgid()}','-v',f'{src}:/lab/h.py:ro']
    if not (cache/'rtws15/websockets/__init__.py').is_file():
        sp.run(base+['-v',f'{cache}:/models',image,'python3','-m','pip','install','--disable-pip-version-check','--no-cache-dir','--no-deps','--target=/models/rtws15','websockets==15.0.1'],check=True)
    if not (cache/'haaniye-path').is_file():
        sp.run(base+['-v',f'{cache}:/models',image,'python3','/lab/h.py','prepare'],check=True)
    if not secret.exists():
        pw=getpass.getpass('SIP password 300 (saved locally, once): ')
        valid('192.168.10.10','444',5060,pw)
        with secret.open('x') as out:out.write(pw)
    if secret.is_symlink() or secret.stat().st_uid!=os.getuid() or secret.stat().st_mode & 0o077:sys.exit('Check SIP file permissions')
    check()
    print('Test only: 444 -> 300, 192.168.10.10 UDP 5060. One call.')
    print('Paid OpenAI Realtime: caller audio streamed throughout this call.')
    cmd=base+['-v',f'{cache}:/models:ro','-v',f'{secret}:/lab/sip-pass:ro','--network','host','--name','lotus-single300','--init','-it','--tmpfs','/tmp:rw,nosuid,nodev,size=32m,mode=1777','-e','HF_HUB_OFFLINE=1',image,'python3','/lab/h.py','phone']+args
    sys.exit(sp.call(cmd))
if __name__=='__main__':
    if sys.argv[1:]==['prepare'] and __file__=='/lab/h.py':
        prepare()
    elif sys.argv[1:2]==['phone'] and __file__=='/lab/h.py':
        signal.signal(signal.SIGTERM,lambda *_:sys.exit(0))
        try:main()
        except (KeyboardInterrupt,EOFError,ConnectionResetError,BrokenPipeError):pass
        except Exception as e:
            print('STOP:',type(e).__name__,getattr(getattr(e,'response',None),'status_code',''),str(e)[:160] if isinstance(e,(RuntimeError,TimeoutError)) else 'Check settings')
            sys.exit(1)
        finally:
            shutil.rmtree(D,ignore_errors=True)
            print('Test ended.')
    else:launch()
