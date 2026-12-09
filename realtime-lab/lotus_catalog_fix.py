"""Patch V4 local catalog routing only; never starts or stops a service."""
import ast
import datetime
import os
import re
import runpy
import shutil
from pathlib import Path

p = Path('managed_voice.py')
s = p.read_text(encoding='utf-8')
marker = '# LOTUS CATALOG FIX V1'
anchor = "    if stock and not price: return 'موجودی لحظه‌ای رو ندارم؛ باید واحد فروش تأیید کنه.'"
replacement = '''    # LOTUS CATALOG FIX V1
    catalog = bool(re.search(r'(?:چی\\s*ها|چیا|چه\\s*(?:مدل|وزن|محصول|نوع|جور)|کدوم\\s*(?:مدل|وزن)|چه چیزهایی|لیست\\s*(?:مدل|وزن|محصول))', q))
    if catalog and not weights and qty is None and not re.search(TECH,q) and not total:
        if not rows and wire is None:
            return 'مدل‌های تأییدشده در لیست مشخص نیست. لطفاً با واحد فروش هماهنگ کنید.'
        groups = {}
        for c,w,p in rows:
            if column and c != int(column[1]): continue
            groups.setdefault(c,[]).append(w)
        items = [f'{c} ستون، وزن‌های ' + '، '.join(map(str, sorted(set(ws)))) + ' گرم' for c,ws in sorted(groups.items())]
        if wire is not None and not column: items.append('سیم رابیتس بندی فیلارک')
        if not items: return 'مدلی با این مشخصات در لیست ثبت نشده. موجودی باید تأیید بشه.'
        return 'در لیست ما ' + '؛ '.join(items) + ' ثبت شده. موجودی باید تأیید بشه. کدوم وزن مدنظرتونه؟'
    if stock and not price: return 'موجودی لحظه‌ای رو ندارم؛ باید واحد فروش تأیید کنه.' '''.rstrip()
anchor2 = "    if len(matches)!=1: return 'قیمت دقیق این مدل در لیست مشخص نیست؛ لطفاً با واحد فروش هماهنگ کنید.'"
replacement2 = '''    if len(matches)!=1:
        if not matches and pool:
            target=weights[0]
            options=sorted({r[1] for r in pool},key=lambda w:(abs(w-target),w))[:2]
            if options:
                return f'وزن {target} گرم در لیست قیمت ثبت نشده. وزن‌های نزدیک ثبت‌شده '+ ' و '.join(map(str,options)) +' گرم هستن. کدوم مدنظرتونه؟'
        return 'قیمت دقیق این مدل در لیست مشخص نیست؛ لطفاً با واحد فروش هماهنگ کنید.' '''.rstrip()
if marker in s:
    raise SystemExit('Already patched')
if s.count(anchor)!=1 or s.count(anchor2)!=1:
    raise SystemExit('Unexpected source; no files changed')
new=s.replace(anchor,replacement).replace(anchor2,replacement2)
compile(new,str(p),'exec')
# Test actual local function with no network or credential access.
parser=runpy.run_path('lotus_price_parser.py')
ns={'re':re, **{k:v for k,v in parser.items() if k.startswith('_lotus_')}}
for node in ast.parse(new).body:
    if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id in {'PRICE','STOCK','ORDER','MONEY','TECH'} for t in node.targets) or isinstance(node,ast.FunctionDef) and node.name=='local_reply':
        exec(compile(ast.Module(body=[node],type_ignores=[]),str(p),'exec'),ns)
knowledge='9 ستون 460 گرم 195000 تومان\n13 ستون 820 گرم 245000 تومان\n13 ستون 880 گرم 255000 تومان\nسیم رابیتس بندی فیلارک 188000 تومان'
def ask(*qs,k=knowledge):
    return ns['local_reply']([{'role':'user','content':q} for q in qs],k)
r=ask('خب تو چیا داری؟'); assert r and '820' in r and '880' in r and 'موجودی باید' in r,r
r=ask('قیمت 840 گرمی چنده؟'); assert r and '840' in r and '820' in r and '880' in r and '245000' not in r,r
r=ask('قیمت 820 گرمی چنده؟'); assert '245000' in r,r
r=ask('820 گرمی موجود داری؟'); assert 'تأیید' in r and '245000' not in r,r
r=ask('چه وزنی داری؟',k='13 ستون 970 گرم 275000 تومان'); assert '970' in r and '820' not in r,r
backup=Path('backups')/('catalog-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
backup.mkdir(parents=True,mode=0o700)
shutil.copy2(p,backup/p.name)
tmp=p.with_name(p.name+'.catalog.tmp')
with tmp.open('x',encoding='utf-8') as f:
    f.write(new); f.flush(); os.fsync(f.fileno())
os.chmod(tmp,p.stat().st_mode & 0o777)
os.replace(tmp,p)
print('CATALOG PATCH OK; backup:',backup/p.name)
