"""python ab.py <seed> default [years=5]: deaths, bereavement records, population and median cash per year.
The legacy mode was removed together with CIVCHAT_BEREAVEMENT_LEGACY;
the mode argument is kept only so old invocations fail with that
message instead of silently running the default measurement."""
import sys,os,json,statistics
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
seed,mode=int(sys.argv[1]),sys.argv[2];Y=int(sys.argv[3]) if len(sys.argv)>3 else 5
if mode!='default':raise SystemExit('legacy mode removed: CIVCHAT_BEREAVEMENT_LEGACY no longer exists; pass mode=default')
import shutil,engine as e,run,adaptive,development_cycle as cycle,emotions
root=Path(f'/tmp/exp/b_{mode}_{seed}');shutil.rmtree(root,ignore_errors=True);run.fork(run.save_dir('year0'),root)
w,p=run.load(root);w['seed']=seed;adaptive.configure(w,'adaptive');cycle.configure(w,'off',require_review=False);emotions.initialize(w);rows=[];prev=0
def grief():return sum(1 for h in w.get('emotion_records',{}).values() for r in h if r['context']['kind']=='death')
for _ in range(Y*4):
    p,done=e.step(w,p,novelty=False)
    if w['period']%4==0:
        d=w['event_counts'].get('death',0)
        cash=[w['money'][k]/100 for k,a in w['actors'].items() if a['type']=='person' and e.live(a)]
        rows.append(dict(year=w['period']//4,deaths=d-prev,pop=w['population_history'][-1],median_cash=round(statistics.median(cash),1),grief_records=grief(),mourning=len(w.get('mourning',{}))));prev=d
shutil.rmtree(root,ignore_errors=True)
print(json.dumps(dict(seed=seed,mode=mode,rows=rows)))
