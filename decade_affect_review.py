"""Run a ten-year baseline with explicit human/host annual review input.

Importing this module runs nothing (C-20, 2026-12-21 review): the
run starts only from main(), under the __main__ guard below.
"""
import sys,json,time
from pathlib import Path
import play,engine as e,development_cycle as cycle
from collections import Counter
from copy import deepcopy
def brief(w):
    a=w['development_cycle']['annual'][str(w['period'])];r=w['reports'][-1];v=a['events']
    return dict(year=a['year'],period=a['period'],phase=a['phase'],adult_count=r['adult_count'],children=r['minor_count'],median=r['median_sol'],p10=r['p10_sol'],p90=r['p90_sol'],arrears=r['arrears_count'],events={k:v.get(k,0) for k in ['birth','death','marriage','majority','migration','culture_transmission','life_knowledge','faith_change','sale','exchange','life_choice','novelty_request']},mining=a['mining'],device=r['mining_program']['devices'],affect=a['affect']['total'],effects=a['affect']['effects']['counts'],outliers=a['affect']['sampling_slots'],flags=a['flags'],sample=[{'id':x['id'],'name':x['name'],'age':x['age'],'cash':x['cash'],'goal':x['goal'],'spouse':x['spouse'],'faith':x['faith'],'alive':x['alive']} for x in a['life']['cohort'][:3]],known_characters=[dict(id=k,name=w['actors'][k]['name'],age=w['actors'][k].get('age'),cash=e.amount(w,k)/100,occupation=w['actors'][k].get('occupation'),alive=e.live(w['actors'][k]),goal=w['actors'][k].get('life',{}).get('goal'),spouse=w['actors'][k].get('spouse')) for k in ('01','02','03')])
def review(root,w,p):
    row=brief(w);print('ANNUAL '+json.dumps(row,ensure_ascii=False),flush=True)
    answer=sys.stdin.readline()
    if not answer:raise SystemExit('review pending; resume later')
    review=json.loads(answer);cycle.review(w,review)
    play.commit(root,w,p)
    print('REVIEWED '+str(w['period']),flush=True)
def main():
    root=Path('run_affect_decade')
    root.mkdir(exist_ok=True)
    w,p=play.read(root)
    if w is None:w,p=play.read(Path('run_affect_dynamics_zero'))
    if cycle.due(w):review(root,w,p)
    while w['period']<40:
        start=time.monotonic()
        for _ in range(4):
            if cycle.phase(w)!='off':raise RuntimeError('unexpected creation phase')
            p=play.advance(w,p,None,'host')
            if w['request']:raise RuntimeError('unexpected novelty')
        e.audit(w,p)
        print('TIMING '+str(round(time.monotonic()-start,2)),flush=True)
        review(root,w,p)
    print('DONE',flush=True)
if __name__=='__main__':
    main()
