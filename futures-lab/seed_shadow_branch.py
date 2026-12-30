"""Publish existing frozen shadow registration and public history, without modifying main."""
from pathlib import Path
import hashlib, json, subprocess, tempfile, shutil

BRANCH='shadow-data'
HIST=Path('backtests/bybit-multi-v07/ETHUSDT/bybit-linear-ethusdt.json')
STATE=Path('backtests/futures-shadow-v10/state.json')
LOCK=Path('futures-lab/selection-lock-v0.9.json')

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def git(*args,cwd=None): return subprocess.check_output(['git',*args],cwd=cwd,text=True).strip()

def validate(root):
    s=json.loads((root/STATE).read_text()); lock=json.loads((root/LOCK).read_text())
    h=sha(root/HIST)
    if s['version']!='futures-shadow-v10' or s['realTrading'] is not False or s['approved'] is not False or h!=s['historyHash'] or h!=lock['inputHashes']['ETHUSDT']:
        raise ValueError('Frozen registration/history mismatch')
    if not s['codeHashes'] or any(sha(root/'futures-lab'/name)!=v for name,v in s['codeHashes'].items()):
        raise ValueError('Frozen source mismatch')
    if (root/HIST).stat().st_size>=95_000_000:raise ValueError('History too large for this branch workflow')
    files={HIST:'history.json',STATE:'state.json'}
    if s.get('extensionFile'):
        name=s['extensionFile']
        if Path(name).name!=name or not name.startswith('extension-') or not name.endswith('.json'):raise ValueError('Invalid extension path')
        p=STATE.parent/name
        if sha(root/p)!=s['extensionHash']:raise ValueError('Extension mismatch')
        files[p]=name
    elif s.get('extensionHash') or s.get('lastObservedEnd') is not None:raise ValueError('Missing extension')
    return s,files

def main():
    root=Path(git('rev-parse','--show-toplevel'))
    s,files=validate(root)
    if git('ls-remote','--heads','origin',BRANCH,cwd=root):raise ValueError('Remote shadow-data already exists; never overwrite')
    if git('branch','--list',BRANCH,cwd=root):raise ValueError('Local shadow-data already exists; inspect before retrying')
    with tempfile.TemporaryDirectory(prefix='calatrava-shadow-') as tmp:
        work=Path(tmp)/'work'
        git('worktree','add','--detach',str(work),'HEAD',cwd=root)
        try:
            git('switch','--orphan',BRANCH,cwd=work)
            for p,name in files.items():shutil.copyfile(root/p,work/name)
            git('add','--',*files.values(),cwd=work)
            git('commit','-m','data: preserve registered ETH shadow experiment',cwd=work)
            # No force push. A concurrent initialization must fail rather than overwrite.
            git('push','origin',f'HEAD:refs/heads/{BRANCH}',cwd=work)
            print('Published',BRANCH,'registeredAt',s['registeredAt'],'start',s['start'],'history',s['historyHash'])
        finally:
            git('worktree','remove','--force',str(work),cwd=root)

if __name__=='__main__':main()
