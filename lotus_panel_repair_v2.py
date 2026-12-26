"""LotusPro UI repair. Keeps Voice, SIP, API and selected providers running."""
from pathlib import Path
import re,subprocess as sp,sys,json,os,hashlib,fcntl
def fix(s):
    def sub(a,b):
        nonlocal s
        if s.count(a)!=1 and a.startswith(('if([...root','if(!r.ok){let a','id="lsMsg"')):
            print('Custom studio control preserved.')
            return
        if s.count(a)!=1:raise ValueError('Incompatible panel near '+a[:45])
        s=s.replace(a,b)
    sub('<section id="ep" hidden>','<section id="ep" data-repair="r2" hidden>')
    s=re.sub(r'(<button data-p="000">)[^<]+',lambda m:m[1]+"Groq + Dilara • بدون OpenAI",s)
    s,n=re.subn(r'(id="epSave"[^>]*>)[^<]*(?=</button>)',lambda m:m[1]+"ذخیرهٔ انتخاب موتورها",s)
    if n!=1:raise ValueError("Missing epSave")
    s,n=re.subn(r'(id="lsSave"[^>]*>)[^<]*(?=</button>)',lambda m:m[1]+"ذخیرهٔ دانش و تنظیمات مکالمه",s)
    if n!=1:raise ValueError("Missing lsSave")
    sub('<p id="epLink"', '''<div class="out"><button type="button" id="epDirect">انتقال به Groq + Dilara و ذخیره</button>
<div id="epCheck" role="status"></div></div><p id="epLink"''')
    sub("const r=await fetch(url+path,opt)", """const r=await fetch(url+path,{...opt,signal:typeof AbortSignal.timeout==='function'?AbortSignal.timeout(path?45000:12000):undefined})
 if(r.status===401||r.status===403&&body)throw Error('نشست یا مجوز ذخیره معتبر نیست. دوباره با حساب مدیر وارد شوید.')
 if(r.status===409&&body)throw Error('نسخه تغییر کرده یا کلید موجود نیست. بازخوانی کنید و دوباره انتخاب کنید.')
 if(r.status>=500)throw Error('خطای سرور هنگام خواندن یا ذخیره تنظیمات. کد '+r.status)""")
    sub("if(reset){q('Accept').checked=false;msg('')}","""if(reset){q('Accept').checked=false;msg('')}
 q('Direct').disabled=busy
 q('Check').textContent='انتخاب فرم  •  '+describe(p)+(Object.keys(p).some(k=>data.profile[k]!==p[k])?'  •  ذخیره نشده':'  •  مطابق سرور')
 if(reset&&paid&&Object.keys(p).some(k=>data.profile[k]!==p[k]))msg('برای ذخیره، تأیید مصرف OpenAI را علامت بزنید.')""")
    sub("if(r.status===403&&!body)return null","if(r.status===403&&!body){if(data)throw Error('مجوز مدیر را بازبینی کنید.');return null}")
    sub("q(id).oninput=()=>render()","q(id).oninput=()=>render()\nfor(const id of [...stages,'voice','Speed','Fallback'])q(id).onchange=()=>render()")
    a=s.index("q('Save').onclick=async()",s.index('<section id="ep"'))
    b=s.index("for(const b of q('Tests')",a)
    s=s[:a]+"""async function commit(direct=false){
 if(busy||!data)return
 const p=direct?{...data.profile,stt:'groq',chat:'groq',tts:'edge',fallback:false}:profile()
 if(bits(p)==='000')p.fallback=false
 if(direct&&!confirm('برای تماس‌های بعدی شنیدن و مکالمه روی Groq و صدا روی Dilara ذخیره شود؟ تغییرات ذخیره‌نشدهٔ فرم موتورها کنار گذاشته می‌شوند.'))return
 if(bits(p)!=='000'&&!q('Accept').checked){msg('ابتدا مصرف اعتبار را تأیید کنید.',true);return}
 busy=true;render(false);msg('در حال بررسی و ذخیره…')
 try{
   let fresh=await send()
   if(!fresh||fresh.rev!==data.rev){if(fresh)show(fresh);throw Error('نسخه جدید بارگیری شد. انتخاب را دوباره انجام دهید.')}
   if(Object.keys(p).some(k=>fresh.profile[k]!==p[k])){
     await send('',JSON.stringify({rev:fresh.rev,profile:p,accept:bits(p)!=='000'&&q('Accept').checked}),{'Content-Type':'application/json'})
   }
   const d=await send()
   if(!d||Object.keys(p).some(k=>d.profile[k]!==p[k]))throw Error('ذخیره تأیید نشد. بازخوانی کنید.')
   show(d);msg('ذخیره روی سرور تأیید شد • نسخه '+fa(d.rev)+' • از تماس بعد')
 }catch(e){msg(e.message,true)}finally{busy=false;render(false)}
}
q('Direct').onclick=()=>commit(true)
q('Save').onclick=()=>commit(false)
""" +s[b:]
    sub("if(!r.ok){let a=await r.json()", """if(r.status===403||r.status===401)throw Error('دسترسی ذخیره ندارید. دوباره با حساب مدیر وارد شوید.')
 if(r.status===422){const x=await r.json().catch(()=>({}));throw Error('مقدار نامعتبر در بخش '+(x.detail?.[0]?.loc?.at(-1)||'مکالمه')+' • بازه اعداد و قالب فرهنگ لغات را بررسی کنید.')}
 if(!r.ok){let a=await r.json()""")
    # Replace only the call pair within the studio handler, independent of localized text.
    q=re.compile(r"""await\s+api\(\s*['"]config['"]\s*,\s*body\s*\)\s*;\s*await\s+load\(\s*\)""")
    if len(q.findall(s))==1:
        s=q.sub("""const checkedStudioResult=await api('config',body);await load();if(checkedStudioResult.rev!==cfg.rev)throw Error('نسخه تغییر کرده، دوباره بررسی کنید.')""",s)
    else:
        print('Studio custom handler preserved. Verify by reloading.')
    sub("if([...root.querySelectorAll('input')].some(a=>!a.reportValidity()))return","""for(const a of root.querySelectorAll('input'))if(!a.checkValidity()){
 const i=[...root.querySelectorAll('article')].indexOf(a.closest('article'));if(i>=0)root.querySelectorAll('nav button')[i].click();a.reportValidity();msg('مقدار مشخص‌شده را اصلاح کنید.');return
 }""")
    sub('id="lsMsg"','style="overflow-wrap:anywhere" id="lsMsg"')
    for ident in ('ls','ep'):
        a=s.index('<section id="'+ident+'"')
        b=s.index('</section>',a)
        s=s[:a]+s[a:b].replace('<button ','<button type="button" ').replace('type="button" type="button"','type="button"')+s[b:]
    return s
def require(cond,msg):
    if not cond:raise SystemExit('STOP: '+msg)
def docker(*args):
    return sp.check_output(['sudo','docker',*args],text=True).strip()
def digest(b):return hashlib.sha256(b).hexdigest()
def run(action):
    require(action in ('check','repair','undo') and os.getuid()!=0,'Use smk: check / repair / undo')
    D=Path.home()/'.local/share/lotus-panel-7000'
    page=D/'pro-v1/ai_center.html'
    saved=D/'before-dashboard-r2.html'
    lock=(D/'lock').open('a')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    sp.run(['sudo','-v'],check=True)
    root='forushyar-cloud-7000-'
    api=root+'api-1';voice=root+'voice-1'
    info=json.loads(docker('inspect',api,voice))
    panel='/app/app/static/ai_center.html'
    for x in info:
        m={i['Destination']:i for i in x['Mounts']}
        require(x['State']['Running'],'Container stopped: '+x['Name'])
        require(m.get('/lotus-profile',{}).get('Source')==str(D/'state'),'Different settings mount: '+x['Name'])
        if x['Name']=='/'+api:
            require(m['/lotus-profile']['RW'],'API state mount is read only')
            require(m.get(panel,{}).get('Source')==str(page),'Unknown panel path')
    require(page.is_file() and not page.is_symlink() and page.stat().st_uid==os.getuid(),'Not the expected dashboard owner')
    def livehash():
        return docker('exec',api,'python','-c',f'import hashlib;print(hashlib.sha256(open({panel!r},"rb").read()).hexdigest())')
    old=page.read_bytes()
    require(livehash()==digest(old),'API has a different file mounted')
    probe="""import os,json
from pathlib import Path
p=Path('/lotus-profile')
d=json.loads((p/'settings.json').read_text())
c=d['profile']
print(d['rev'],c['stt'],c['chat'],c['tts'],'studio',json.loads((p/'studio.json').read_text()).get('rev') if (p/'studio.json').exists() else 0)
"""
    if action!='undo':
        a=docker('exec',api,'python','-c',probe)
        v=docker('exec',voice,'python','-c',probe)
        print('API:',a,'\nVoice:',v)
        require(a==v,'Different settings. Retry after concurrent edits finish.')
        perm=docker('exec',api,'python','-c',"""import os,tempfile
from pathlib import Path
p=Path('/lotus-profile')
print('dir',os.access(p,os.W_OK|os.X_OK),'lock',not (p/'lock').exists() or os.access(p/'lock',os.W_OK))
""")
        print('API write access:',perm)
        require('False' not in perm,'State permissions issue. No UI changes made.')
    if action=='undo':
        require(saved.is_file() and not saved.is_symlink(),'No backup')
        new=saved.read_bytes()
        require(fix(new.decode()).encode()==old,'Dashboard changed after update')
    else:
        if b'data-repair="r2"' in old:
            print('Dashboard R2 already installed.');return
        new=fix(old.decode()).encode()
        if action=='check':print('PASS R2. No changes.');return
        if saved.exists():require(not saved.is_symlink() and saved.read_bytes()==old,'Backup conflicts')
        else:
            with saved.open('xb') as f:
                os.fchmod(f.fileno(),0o600);f.write(old);f.flush();os.fsync(f.fileno())
    # Preserve the bind-mounted inode. Overwrite only the dashboard HTML.
    def write(b):
        with page.open('r+b') as f:
            f.write(b);f.truncate();f.flush();os.fsync(f.fileno())
    require(page.read_bytes()==old,'Concurrent edit')
    try:
        write(new)
        require(livehash()==digest(new),'Dashboard bind did not refresh')
    except BaseException:
        write(old);raise
    print('OK',action,'- Ctrl+F5 /ai-center. No engine changed.')
if __name__=='__main__':run(sys.argv[1] if len(sys.argv)>1 else 'check')
