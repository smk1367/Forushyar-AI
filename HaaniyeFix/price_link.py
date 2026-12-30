import asyncio, socket, os, tempfile, subprocess, threading, time, stat
from pathlib import Path
from contextlib import contextmanager

def allowed(lines):
    rows=[line.split('!') for line in lines.splitlines() if '!' in line]
    return (len(rows)==1 and len(rows[0])>=8 and rows[0][2]=='300'
            and rows[0][5].lower()=='audiosocket' and rows[0][7]=='444')

def guard(sock,stop,pbx):
    sock.settimeout(.3)
    while not stop.is_set():
        try:
            client,_=sock.accept()
        except socket.timeout:
            continue
        except OSError:
            return
        with client:
            try:
                ok=allowed(pbx('core show channels concise'))
                client.sendall(b'Y' if ok else b'N')
            except BaseException:
                pass

async def relay(reader,writer,root='/price'):
    async with asyncio.timeout(4):
        r,w=await asyncio.open_unix_connection(root+'/gate')
        try:
            if await r.read(1)!=b'Y':
                print('Haaniye rejected: expected single 444 -> 300 AudioSocket')
                return
        finally:
            w.close()
        src,dest=await asyncio.open_unix_connection(root+'/audio')
    async def pump(rx,tx):
        while data:=await rx.read(8192):
            tx.write(data)
            await tx.drain()
    jobs=[asyncio.create_task(pump(reader,dest)),asyncio.create_task(pump(src,writer))]
    try:
        await asyncio.wait(jobs,return_when=asyncio.FIRST_COMPLETED)
    finally:
        for j in jobs:j.cancel()
        dest.close()
        await asyncio.gather(*jobs,return_exceptions=True)

def preflight():
    cache=Path.home()/'.cache/lotus-single300-v1'
    for f in ('haaniye-path','rtws15/websockets/__init__.py'):
        if not (cache/f).is_file():raise SystemExit('Missing Haaniye cache: '+f)
    subprocess.run(['sudo','-n','docker','image','inspect','lotus-single300:v1'],stdout=subprocess.DEVNULL,check=True)
    return cache

@contextmanager
def worker(key,pbx,docker,label):
    cache=preflight()
    name='lotus-haaniye-'+label[:12]
    with tempfile.TemporaryDirectory(prefix='hp-',dir='/tmp') as tmp:
        link=Path(tmp)/'link'
        link.mkdir(mode=0o755)
        link.chmod(0o711)
        stop=threading.Event()
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(str(link/'gate'))
            (link/'gate').chmod(0o666)
            sock.listen(2)
            threading.Thread(target=guard,args=(sock,stop,pbx),daemon=True).start()
            src=Path(__file__).with_name('price_worker.py').resolve()
            cmd=['sudo','-n','docker','run','--rm','--pull=never','--name',name,'-i','--init',
                 '--user',f'{os.getuid()}:{os.getgid()}','--read-only','--cap-drop=ALL',
                 '--security-opt=no-new-privileges','--cpus=2','--memory=1200m',
                 '--tmpfs','/tmp:rw,noexec,nosuid,size=32m,mode=1777',
                 '-v',str(cache)+':/models:ro','-v',str(src)+':/lab/price_worker.py:ro',
                 '-v',str(link)+':/link','lotus-single300:v1','python3','-Bu','/lab/price_worker.py']
            p=subprocess.Popen(cmd,stdin=subprocess.PIPE,text=True)
            try:
                p.stdin.write(key+'\n')
                p.stdin.close()
                for _ in range(120):
                    if p.poll() is not None:raise SystemExit('Haaniye worker stopped')
                    if (link/'audio').is_socket() and stat.S_IMODE((link/'audio').stat().st_mode)==0o666:break
                    time.sleep(.25)
                else:raise SystemExit('Haaniye startup timeout')
                yield str(link)
            finally:
                stop.set()
                if p.poll() is None:docker('rm','-f',name,optional=True)
                p.wait(timeout=10)
