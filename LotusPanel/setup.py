"""Run as smk. The default action is a non-mutating check."""
import os,sys,subprocess as sp,json,getpass,tempfile,shutil,fcntl,hashlib
from pathlib import Path
H=Path(__file__).resolve().parent
D=Path.home()/".local/share/lotus-panel-7000"
P=Path.home()/"for/Forushyar-AI-7000"
project="forushyar-cloud-7000"
base=["compose","-p",project,"--env-file",".env","-f","compose.cloud.yml","-f",".secrets/phone-compose.json"]
def docker(*a,quiet=True):
    p=sp.run(["sudo","docker",*map(str,a)],check=True,text=True,stdout=sp.PIPE if quiet else None)
    return (p.stdout or "").strip()
def ensure(ok,why):
    if not ok:sys.exit("STOP: "+why)
def cname(s):return project+"-"+s+"-1"
def inspect(s):return json.loads(docker("inspect",cname(s)))[0]
def pinned(info):
    tag=info["Config"]["Image"]
    ensure(docker("image","inspect","-f","{{.Id}}",tag)==info["Image"],"Image tag changed: "+tag)
    return tag
def write(p,s,perm=0o644):
    with tempfile.NamedTemporaryFile(mode="w",dir=p.parent,delete=False) as tmp:
        tmp.write(s)
        os.fchmod(tmp.fileno(),perm)
    os.replace(tmp.name,p)
def up(files,*services):
    docker(*base,*sum((["-f",str(D/f)] for f in files),[]),"--profile","phone","up","-d","--no-deps","--pull","never","--no-build","--wait","--wait-timeout","160",*services,quiet=False)
def main():
    action=sys.argv[1] if len(sys.argv)==2 else "check"
    ensure(action in ["install","check","undo","start-phone","stop-phone","key"],"Unknown command")
    ensure(os.getuid()!=0,"Use python3 setup.py as the normal user, without sudo")
    os.chdir(P);os.umask(0o077)
    for name in [".env",".secrets/phone-compose.json","compose.cloud.yml","cloud-phone/gateway.py"]:
        ensure(Path(name).is_file(),name+" missing")
    sp.run(["sudo","-v"],check=True)
    if action=="stop-phone":
        for op in [["update","--restart=no"],["stop"]]:docker(*op,cname("sip"),cname("voice"))
        print("Phone stopped");return
    ensure(not any(inspect(s)["State"]["Running"] for s in ("voice","sip")),"Phone is running. Stop it in an idle window first.")
    api=inspect("api")
    ensure(api["State"]["Running"] or action=="undo","API must be running")
    ensure(api["Config"]["Labels"].get("com.docker.compose.project")==project,"Wrong project")
    if action=="check":
        with tempfile.TemporaryDirectory() as t:
            build(Path(t),api,False)
        return
    D.mkdir(parents=True,mode=0o700,exist_ok=True)
    ensure(not D.is_symlink() and D.stat().st_uid==os.getuid(),"Unsafe settings path")
    D.chmod(0o700)
    lock=(D/"lock").open("a")
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    if action=="undo":
        ensure(any(m["Destination"]=="/lotus-profile" for m in api["Mounts"]),"Panel is not active")
        ensure((D/"original.json").exists(),"No previous installation")
        up(["original.json"],"api")
        print("API restored. Phone remains stopped. Private settings retained in",D)
        return
    if action=="start-phone":
        ensure((D/"phone.json").exists() and (D/"installed").exists(),"No compatible phone setup")
        ensure(any(m["Destination"]=="/lotus-profile" for m in api["Mounts"]),"Panel is not active")
        ensure((D/"installed").read_text()==hashlib.sha256(Path("cloud-phone/gateway.py").read_bytes()).hexdigest(),"Gateway changed. Recheck before starting.")
        src=Path(".secrets/source-dir")
        if src.exists():
            old=Path(src.read_text().strip())
            ensure(old.is_dir(),"Cannot check previous PBX project")
            active=sp.check_output(["sudo","docker","compose","ps","--status","running","-q","sip","voice"],cwd=old,text=True)
            ensure(not active.strip(),"Other voice project running")
        if shutil.which("ss"):
            ensure(not any(x.split()[3].endswith((":9073",":9074")) for x in sp.check_output(["ss","-ltnH"],text=True).splitlines()),"AudioSocket ports in use")
        ensure(input("Verify extension 300 is unused. Type START300 to register: ")=="START300","Cancelled")
        try:
            up(["panel.json","phone.json"],"voice")
            docker("exec",cname("voice"),"python","-c","import os;assert '_freeze_profile' in open('/app/gateway.py').read();open('/lotus-secret/key').read();os.listdir('/lotus-profile')")
            up(["panel.json","phone.json"],"sip")
        except BaseException:
            docker("stop",cname("sip"),cname("voice"));raise
        print("Phone started. Verify FY300 profile= in voice logs on next call.");return
    ensure(action=="key" or not any(m["Destination"]=="/lotus-profile" for m in api["Mounts"]),"Already installed. Use key or undo.")
    if action=="key":ensure((D/"panel.json").exists(),"Install first")
    if action=="install": build(D,api,True)
    key=getpass.getpass("OpenAI key (hidden, Enter keeps existing key or skips): ").strip()
    # A private directory is mounted, so key rotation does not leave stale file binds.
    (D/"secret").mkdir(exist_ok=True)
    (D/"secret").chmod(0o711)
    if key:
        ensure(key.startswith("sk-") and not any(x.isspace() for x in key),"Invalid format")
        write(D/"secret/key",key,0o444)
    elif not (D/"secret/key").exists():write(D/"secret/key","",0o444)
    if action=="key":print("Key settings updated");return
    try:
        up(["panel.json"],"api")
        docker("exec",cname("api"),"python","-c","import os;assert os.access('/lotus-profile',os.W_OK);open('/lotus-secret/key').read()")
    except BaseException:
        print("Rolling back API");up(["original.json"],"api");raise
    write(D/"installed",hashlib.sha256(Path("cloud-phone/gateway.py").read_bytes()).hexdigest())
    print("Dashboard installed at /ai-center. Voice and SIP remain stopped.")
def build(dest,api,install):
    tag=pinned(api)
    root=docker("exec",cname("api"),"python","-c","import app,pathlib;print(pathlib.Path(next(iter(app.__path__))).resolve())")
    ensure(root.startswith("/") and "\n" not in root,"Cannot locate application")
    def read(path):return docker("exec",cname("api"),"python","-c","import sys;print(open(sys.argv[1]).read())",root+"/"+path)
    changed=docker("diff",cname("api")).splitlines()
    edits=[x for x in changed if x[2:].startswith(root+"/") and x.endswith((".html",".py",".js",".css"))]
    ensure(not edits,"Code exists only in the writable API layer. Preserve it in the image before recreation.")
    src=read("main.py")
    page=read("static/ai_center.html")
    ensure("ai_analytics" in src and "app.include_router" in src and page.count("<main>")==1 and 'id="ep"' not in page,"Unknown AI dashboard")
    docker("exec",cname("api"),"python","-c","import httpx;from app.security import require_csrf;from app.api.auth import current_employee")
    write(dest/"main.py",src+"\nfrom app.api.engines300 import router as engine_router\napp.include_router(engine_router)\n")
    write(dest/"ai_center.html",page.replace("<main>","<main>"+(H/"panel.html").read_text()))
    write(dest/"engines.py",(H/"engines.py").read_text())
    for p in ("engines.py","main.py"):compile((dest/p).read_text(),p,"exec")
    print("Dashboard compatible. API image:",tag)
    proc=sp.run([sys.executable,H/"build_voice.py","cloud-phone/gateway.py",dest/"gateway.py"])
    if proc.returncode:print("PHONE ADAPTER NOT READY: independent dashboard tests only")
    else:print("Phone source compatible. Live calls not tested.")
    if not install:return
    state=D/"state";state.mkdir(exist_ok=True)
    uid=docker("exec",cname("api"),"id","-u")
    ensure(uid.isdigit(),"Unknown API user")
    sp.run(["sudo","chown",uid,str(state)],check=True)
    sp.run(["sudo","chmod","755",str(state)],check=True)
    secret=str(D/"secret")+":/lotus-secret:ro"
    mounts=[str(D/name)+":"+root+"/"+path+":ro" for name,path in [("main.py","main.py"),("ai_center.html","static/ai_center.html"),("engines.py","api/engines300.py")]]
    def overlay(name,services):write(D/name,json.dumps({"services":services}))
    overlay("original.json",{"api":{"image":tag}})
    overlay("panel.json",{"api":{"image":tag,"environment":{"PANEL300_READY":"0" if proc.returncode else "1"},"volumes":mounts+[secret,str(state)+":/lotus-profile:rw"]}})
    (D/"phone.json").unlink(missing_ok=True)
    if not proc.returncode:
        (D/"gateway.py").chmod(0o644)
        overlay("phone.json",{"voice":{"restart":"no","environment":{"TTS_PROVIDER":"edge","LLM_PROVIDER":"groq","OPENROUTER_FALLBACK":"0","LOG_TRANSCRIPTS":"0","LOTUS_TEST_TEXT_UNTIL":"0"},"volumes":[secret,str(state)+":/lotus-profile:ro",str(D/"gateway.py")+":/app/gateway.py:ro"]},"sip":{"restart":"no"}})
    files=["-f",D/"phone.json"] if (D/"phone.json").exists() else []
    docker(*base,"-f",D/"panel.json",*files,"--profile","phone","config","--quiet")
if __name__=="__main__":main()
