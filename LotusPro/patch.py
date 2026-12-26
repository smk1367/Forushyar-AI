import ast,re
from pathlib import Path
def patch(src):
    tree=ast.parse(src)
    funcs={x.name:x for x in tree.body if isinstance(x,(ast.FunctionDef,ast.AsyncFunctionDef))}
    def part(n):return ast.get_source_segment(src,n)
    def one(a,b):
        nonlocal src
        if src.count(a)!=1:raise ValueError('Unsupported gateway: '+a[:40])
        src=src.replace(a,b)
    call=part(funcs['call'])
    wait=False
    for n in ast.walk(ast.parse(call)):
        if isinstance(n,ast.Await):
            s=ast.get_source_segment(call,n)
            if re.search(r'\b(?:to_thread|run_in_executor)\(\s*(?:None,\s*)?answer\s*,',s) and 'async def say(' in call and call.count(s)==1:
                one(s,'await _waiting('+s[6:]+',say)')
                wait=True
                break
    if not wait:
        print('No direct async answer hook. Waiting phrases disabled.')
    vad=False
    for n in ast.walk(tree):
        if not isinstance(n,ast.FunctionDef) or n.name!='put_nowait':continue
        for node in ast.walk(n):
            if not isinstance(node,ast.If) or not any(isinstance(x,ast.Call) and getattr(x.func,'attr','')=='_finish' for z in node.body for x in ast.walk(z)):continue
            for cmp in ast.walk(node.test):
                if not isinstance(cmp,ast.Compare) or len(cmp.ops)!=1 or not isinstance(cmp.ops[0],ast.GtE):continue
                lhs,rhs=map(part,[cmp.left,cmp.comparators[0]])
                if re.fullmatch(r'self\._?(?:silence|quiet|silent|sil|trailing|tail)(?:_frames)?',lhs) and ((rhs.isdigit() and 5<=int(rhs)<=100) or re.fullmatch(r'(?:self\.)?[A-Za-z_]*(?:SILENCE|QUIET|END|silence|quiet|end)[A-Za-z_]*(?:FRAMES|frames)',rhs)) and src.count(part(cmp))==1 and re.search(re.escape(lhs)+r'\s*\+=\s*1\b',src):
                    one(part(cmp),lhs+" >= (round(_cfg['end']/20) if _cfg.get('end') else "+rhs+")")
                    vad=True
                    break
    if not vad:
        print('No verified silence counter. RMS adjustment only.')
    # All common reads of the price file use the very same parser.
    orig=ast.get_source_segment(src,next(n for n in ast.parse(src).body if getattr(n,'name','')=='_prices33'))
    one(orig,'''def _prices33(raw,w):
    rows,wire=_lotus_parse_prices(raw)
    matches=[(str(c),str(p)) for c,g,p in rows if c==13 and g==w]
    return matches[0] if len(matches)==1 else None''')
    one('def _lotus_context(raw,history):','def _lotus_context(raw,history):\n    raw=_knowledge(raw)')
    s=next(n for n in ast.parse(src).body if getattr(n,'name','')=='_lotus_context')
    ret=next(x for x in ast.walk(s) if isinstance(x,ast.Return))
    old=ast.get_source_segment(src,ret)
    one(old,old+' + "\\n" + _tone()')
    rules=next(x.value for x in ast.walk(tree) if isinstance(x,ast.Constant) and isinstance(x.value,str) and 'رول نگو' in x.value)
    one('            return await fn(*a,**kw)\n        finally:\n            HELLO=greeting','''            tok=_begin(selected,rev)
            try:
                return await fn(*a,**kw)
            except Exception:
                _note("error")
                raise
            finally:
                _note("end")
                _current.reset(tok)
        finally:
            HELLO=greeting''')
    one('if name=="STT": _lotus_start=t; _lotus_say=0','''if name=="STT":
                _lotus_start=t; _lotus_say=0
                ctx=_current.get()
                if ctx:ctx["turn"]+=1''')
    one('            LOG.info("FY300 %s %.3fs','''            _note(name,txt=value if name in ("STT","ANSWER") else None,ms=round((time.monotonic()-t)*1000),route=label,empty=not bool(value))
            LOG.info("FY300 %s %.3fs''')
    one('            LOG.info("FY300 first_packet','''            _note("packet",ms=round((t-_lotus_say)*1000),total=round((t-_lotus_start)*1000) if _lotus_start else None)
            LOG.info("FY300 first_packet''')
    one('    if not row: return f"برای رابیتس','''    _note("kg",weight=w,qty=q,verified=bool(row))
    if not row: return f"برای رابیتس''')
    one("        LOG.info('FY300 GPT OK","        _note('gpt',model=data.get('model'))\n        LOG.info('FY300 GPT OK")
    one('    kg33=_answer33(history)','''    if history and history[-1].get("role")=="user":
        history=history[:-1]+[dict(history[-1],content=_words(history[-1]["content"]))]
    kg33=_answer33(history)''')

    src=src.replace('        yield from fn(*a,**kw)','        _note("edge")\n        yield from fn(*a,**kw)').replace('        async for block in fn(*a,**kw):yield block','        _note("edge")\n        async for block in fn(*a,**kw):yield block')
    one('async def main():','''async def main():
    global _cfg
    _cfg=_read(_state/'studio.json')
    _snapshot()
    _thread.Thread(target=_private_cleanup,daemon=True).start()''')
    runtime=Path(__file__).with_name('runtime.py').read_text()
    code='\n'+runtime+f'\n_WAIT_OK={wait}\n_VAD_OK={vad}\n_GPT_RULES={rules!r}\n_original_rms=RMS\n_base_requests=requests\n_base_post=requests.post\nrequests=_LocalRequests()\n'
    # Insert before main, after module constants.
    one('async def main():',code+'\nasync def main():')
    compile(src,'gateway.py','exec')
    print('Waiting phrase hook:',wait,'End-of-speech threshold hook:',vad)
    return src
