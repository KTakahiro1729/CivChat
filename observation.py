"""Observation is a projection of persistent actors, never a population control.

The panel is a snapshot taken at each refresh: the ranking key
is fixed within a year, but the eligible set is the actors alive
at that moment, so membership can change inside a year when an
observer dies or a new actor comes of age. A year's panel is
therefore not a fixed cohort -- longitudinal reads must treat
membership as of each period, not as of the year.
"""
VERSION=1

def configure(w,count=None,mode=None):
    if count is not None and (type(count) is not int or count<0):raise ValueError('invalid observer count')
    if mode is not None and mode not in ('full','observed','summary'):raise ValueError('invalid observer log mode')
    state=w.setdefault('observation',dict(version=VERSION,count=25,members={}))
    if count is not None:state['count']=count
    if mode is not None:w['config']['log_mode']=mode
    return state

def refresh(w,api):
    state=w['observation']
    # Nested samples: increasing resolution retains existing IDs in the same year.
    # Independent of action order, existing relationships and any shared RNG.
    year=w['period']//4
    eligible=(k for k,a in w['actors'].items() if api.live(a))
    ids=sorted(eligible,key=lambda k:(api.rng_seed(w,f'observer:{year}:{k}'),k))[:state['count']] if state['count'] else []
    state['members']=dict.fromkeys(ids,True)
    w['tracked']=ids

def members(w):
    return w['observation']['members'] if 'observation' in w else w['tracked']

def audit(w):
    if 'observation' not in w:return
    state=w['observation']
    if state['version']!=VERSION or type(state['count']) is not int or state['count']<0:raise ValueError('invalid observation settings')
    assert len(state['members'])<=state['count']
    assert set(state['members'])==set(w['tracked']) and len(w['tracked'])==len(state['members'])
    assert set(state['members'])<=w['actors'].keys()
