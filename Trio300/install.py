"""Install/restore the two mounted dashboard files. Never start the PBX."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
from run import HERE, API, SIP, VOICE, NAME, info, docker, check, idle

def transform(code,page):
    check('def admin(' in code and 'phone-engines' in code and 'require_csrf' in code,
          'Unknown engine API')
    check(page.count('<main>')==1 and 'id="ep"' in page,'Unknown AI center')
    check('trio300' not in code and 'id="trio300"' not in page,'Trio already installed')
    code+='\n'+(HERE/'routes.inc').read_text()
    compile(code,'engines.py','exec')
    return code,page.replace('<main>','<main>\n'+(HERE/'panel.inc').read_text())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def restart(installed):
    docker('restart','-t','8',API)
    probe="""import http.client
c=http.client.HTTPConnection('127.0.0.1',8000,timeout=3)
c.request('GET','/health/ready')
assert c.getresponse().status==200
c.close()
c.request('GET','/api/v1/phone-engines/trio300')
print(c.getresponse().status)"""
    for _ in range(45):
        if docker('exec',API,'python','-c',probe,optional=True) in (('401','403') if installed else ('404',)):
            return
        time.sleep(1)
    raise RuntimeError('API health or admin route check failed')


def update(paths,new,old,install):
    # Preserve the inodes used by single-file bind mounts.
    try:
        for path,data in zip(paths,new):
            path.write_bytes(data)
        restart(install)
    except BaseException:
        for path,data in zip(paths,old):
            path.write_bytes(data)
        restart(not install)
        raise


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['check','install','undo'])
    action=parser.parse_args().action
    check(os.geteuid()!=0,'Run as smk with sudo -v')
    api=info(API)
    check(api.get('State',{}).get('Running'),'API 7000 unavailable')
    root=Path.home()/'.local/share/lotus-panel-7000'
    mounts={m['Destination']:Path(m['Source']) for m in api['Mounts']}
    check(mounts.get('/lotus-profile')==root/'state','Missing panel profile mount')
    paths=[mounts.get('/app/app/api/engines300.py'),mounts.get('/app/app/static/ai_center.html')]
    for path in paths:
        check(path and path.is_file() and path.resolve().is_relative_to(root.resolve()) and os.access(path,os.W_OK),
              'Missing or incompatible panel file')
    check(paths[0].parent==paths[1].parent,'Mixed dashboard versions')
    backup=root/'trio-backup'
    old=[p.read_bytes() for p in paths]
    if action=='undo':
        check((backup/'manifest').is_file(),'No backup')
        manifest=json.loads((backup/'manifest').read_text())
        check(manifest['paths']==list(map(str,paths)) and manifest['installed']==list(map(digest,old)),
              'Panel changed after installation. No files replaced.')
        new=[(backup/p.name).read_bytes() for p in paths]
        check(manifest['original']==list(map(digest,new)),'Backup mismatch')
    else:
        new=[v.encode() for v in transform(*(x.decode() for x in old))]
        check(not backup.exists(),'Existing backup, check previous installation')
    if action=='check':
        print('TRIO PANEL COMPATIBLE')
        return
    check(not info(NAME) and not info('lotus-live300-test'),'Stop test first')
    check(not info(SIP).get('State',{}).get('Running') or idle(),'SIP busy or unknown')
    if action=='install':
        backup.mkdir(mode=0o700)
        for path,data in zip(paths,old):
            (backup/path.name).write_bytes(data)
        (backup/'manifest').write_text(json.dumps(dict(paths=list(map(str,paths)),installed=list(map(digest,new)),
                                                      original=list(map(digest,old)))))
    try:
        update(paths,new,old,action=='install')
    except BaseException:
        if action=='install' and [p.read_bytes() for p in paths]==old:
            backup.rename(root/('trio-rollback-'+str(time.time_ns())))
        raise
    if action=='undo':
        backup.rename(root/('trio-restored-'+str(time.time_ns())))
        print('ORIGINAL PANEL RESTORED')
    else:
        print('TRIO INSTALLED - open /ai-center as ADMIN, select mode and save')


if __name__=='__main__':
    main()
