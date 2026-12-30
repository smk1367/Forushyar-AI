import audioop, time, sys, json, os, re, threading
from pathlib import Path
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
        self.meter=Meter()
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
            pcm=await aio.to_thread(locked_synth,t)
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
                self.meter.bill(r)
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
lock=threading.Lock()
def locked_synth(text):
    with lock:
        return synth(text)

async def serve(key):
    active=False
    async def call(reader,writer):
        nonlocal active
        if active:
            writer.close()
            return
        active=True
        try:
            line=Line()
            line.buf.extend(hello)
            q=aio.Queue(600)
            await aio.wait_for(race(line.receive(reader,q),line.play(writer),line.voice(),line.wire(key,q)),180)
        except (aio.IncompleteReadError,ConnectionError):
            pass
        except Exception as e:
            print('Haaniye call failed',type(e).__name__)
        finally:
            writer.close()
            active=False
    path='/link/audio'
    async with await aio.start_unix_server(call,path):
        os.chmod(path,0o666)
        print('Haaniye ready')
        await aio.Event().wait()

if __name__=='__main__':
    sys.path.insert(0,'/models/rtws15')
    from websockets.asyncio.client import connect
    models()
    aio.run(serve(sys.stdin.readline().strip()))
