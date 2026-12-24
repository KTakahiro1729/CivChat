"""Seasonal runner. Only engine.py advances the simulation."""
import argparse,json,os,shutil,tempfile,time
from collections import Counter
from pathlib import Path
import engine as e
import econ_base

LABELS={'tool':'仕事用の設備を作り、自分で使う','teach':'作業の教材を作り、人と交流する','hold':'新規活動は見送って資金と時間を温存'}
def view(w,q):
    a=w['actors'][q['actor']]
    tool=any(w['objects'][i]['kind']=='equipment' and
        econ_base.has_holding(w,q['actor'],i,include_borrowed=False)
        for i in a['known_objects'])
    return {'職業':a.get('occupation') or a['name'],'手持ちソル':w['money'][q['actor']]/100,
        '未払ソル':a['arrears']/100,'設備あり':tool,
        '技能（1が最大）':{k:round(a['skills'][k],2) for k in ('work','learn','social')},
        '最近の活動と達成率':[[m['activity'],round(m['reward'],2)] for m in a['memories'][-3:]],
        '新規活動の試行費用':'種類・数量別。基本12時間・0.30 sol＋各単位の費用と時間、売却等は4時間追加' if e.rf.active(w) else '毎回2ソル・40時間'}

def legal(v):
    actions=['hold']
    if v['手持ちソル']>=2 and not v['未払ソル']:
        if v['技能（1が最大）']['work']>=.35:actions.append('tool')
        if v['技能（1が最大）']['learn']>=.35:actions.append('teach')
    return actions

def heuristic(v):
    allowed=legal(v)
    if 'tool' in allowed and not v['設備あり']:return 'tool'
    if 'teach' in allowed:return 'teach'
    return 'hold'

def decide(w,q,port):
    v=view(w,q);options=legal(v)
    a=w['actors'][q['actor']]
    options=[x for x in options if x=='hold' or a['skills']['work' if x=='tool' else 'learn']>=.35]
    default=heuristic(v)
    if default not in options:default='hold'
    if port is not None:raise ValueError('external inference removed')
    return dict(request=q['id'],period=w['period'],view=v,allowed=options,votes=[],
                source='guard' if len(options)==1 else 'rule',
                choice=default,baseline=default)

def enact(w,q,d):
    choice=d['choice']
    if choice not in d['allowed']:raise ValueError('invalid action')
    if choice=='hold':
        q['status']='deferred';w['pending_actors'].pop(q['actor'],None)
        return
    tool=choice=='tool'
    ops=[dict(op='produce',kind='equipment' if tool else 'teaching_material',units=1)]
    if not tool:ops.append(dict(op='share'))
    e.register(w,dict(request=q['id'],name=('仕事用設備' if tool else '作業教材')+' '+q['id'],
        description=LABELS[choice],skill='work' if tool else 'learn',ops=ops))

def step(w,p,port=None,replay=None,enabled=True):
    p,done=e.step(w,p,novelty=enabled)
    if not done:raise RuntimeError('partial season')
    decisions=[]
    for q in w['requests']:
        if q['status']!='pending':continue
        if replay is None:d=decide(w,q,port)
        else:
            d=replay[q['id']]
            if d['view']!=view(w,q) or d['allowed']!=decide(w,q,None)['allowed']:raise ValueError('replay mismatch')
        enact(w,q,d)
        decisions.append(d)
    e.audit(w,p)
    return p,decisions

def _sync_dir(path):
    if hasattr(os,'O_DIRECTORY'):
        fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY)
        try:os.fsync(fd)
        finally:os.close(fd)

def commit(root,w,p,rows):
    path=root/('season-%06d'%w['period'])
    tmp=Path(tempfile.mkdtemp(prefix='.stage-',dir=root))
    try:
        e.save(tmp/'world.json',w)
        if p:p.export(tmp/'physics')
        e.save(tmp/'decisions.json',rows)
        # Durability, matching play.commit: fsync every staged file and
        # the staging directory before the rename, and fsync the run
        # directory after the rename and after LATEST is replaced (E-14).
        for file in tmp.rglob('*'):
            if file.is_file():
                with file.open('rb') as stream:os.fsync(stream.fileno())
        _sync_dir(tmp)
        tmp.rename(path)
        _sync_dir(root)
        latest=root/'LATEST.tmp';latest.write_text(path.name)
        with latest.open('rb') as stream:os.fsync(stream.fileno())
        latest.replace(root/'LATEST')
        _sync_dir(root)
    finally:
        if tmp.exists():shutil.rmtree(tmp)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--run',type=Path,default=Path('run'))
    ap.add_argument('--mode',choices=('rule','off','replay'),default='rule')
    ap.add_argument('--seed',type=int,default=40001)
    ap.add_argument('--actors',type=int,default=1000)
    ap.add_argument('--seasons',type=int,default=4)
    ap.add_argument('--replay',type=Path,default=None)
    args=ap.parse_args()
    if args.seasons<1:ap.error('seasons must be positive')
    if args.mode=='replay' and args.replay is None:ap.error('--mode replay requires --replay <file>')
    root=args.run.resolve()
    root.mkdir(exist_ok=True,parents=True)
    if (root/'LATEST').exists():
        path=root/(root/'LATEST').read_text().strip()
        w=e.load(path/'world.json')
        p=e.Engine.load(path/'physics') if (path/'physics').is_dir() else None
        if w['protocol']!='4.6' or w['phase']!='ready' or w.get('runner')!='CivChat1':raise ValueError('incompatible save')
        e.audit(w,p)
    else:
        w=e.init(args.seed,args.actors);w['runner']='CivChat1';p=None
    replay={d['request']:d for d in e.load(args.replay)} if args.mode=='replay' else None
    start=time.monotonic()
    for _ in range(args.seasons):
        p,rows=step(w,p,None,replay,args.mode!='off')
        w.setdefault('choices',[]).extend(rows)
        w.setdefault('modes',[]).append(args.mode)
        commit(root,w,p,rows)
        print(w['period'],dict(Counter(x['choice'] for x in rows)),dict(Counter(x['source'] for x in rows)),flush=True)
    e.save(root/'choices.json',w['choices'])
    print('seconds',round(time.monotonic()-start,2),'year',w['year'],'season',w['quarter'],'total',w['period'],w['physics_meta'])
if __name__=='__main__':main()
