"""Version 4.7: explicit bounded mechanisms, no interpretation of free text."""
import money_units
# Per-unit hours, cents, list price (assumptions, not empirical estimates).
RECIPES={'equipment':(30,180,360),'teaching_material':(16,60,140),
 'publication':(12,45,110),'creative_work':(20,80,180),'research_report':(45,150,300),
 'service_record':(18,55,120),'club_material':(14,45,100)}
EQUIP_ACT={'work','production','research','maintenance'}
INFO={'teaching_material','publication','research_report','creative_work','club_material'}
import econ_base
def active(w):return w.get('reform_version',0)>=1
def recipe(rule):
    h,c=12,30
    for op in rule['ops']:
        if op['op']=='produce':
            t,m,_=RECIPES[op['kind']];h+=t*op['units'];c+=m*op['units']
        elif op['op']=='organize':h+=24;c+=100
        elif op['op']=='lab_protocol':h+=12;c+=100
        else:h+=4
    return h,c
def validate(proposal,actor):
    p=proposal.get('function')
    if p is None:return
    if not isinstance(p,dict) or set(p)!= {'target','effect'}:raise ValueError('function requires target and effect')
    kinds={o['kind'] for o in proposal['ops'] if o['op']=='produce'}
    if p['effect']=='equipment' and kinds=={'equipment'} and p['target'] in EQUIP_ACT:return
    if p['effect']=='learning' and kinds and kinds<=INFO and p['target'] in actor['skills']:return
    raise ValueError('unsupported function/target/product combination')
def scope(a):
    return a.get('occupation') or a.get('industry') or a['type']
def compatible(o,a,activity=None):
    f=o.get('function')
    return not f or (f['scope']==scope(a) and (activity is None or f['target']==activity) and (f['effect']!='learning' or f['target'] in a.get('skills',{})))
def owns(w,k,oid):
    # Borrowed units are not the holder's own: the older reading,
    # kept through the shared holdings entrance (review110 B-18).
    return econ_base.has_holding(w,k,oid,include_borrowed=False)
def ownership_index(w,k):
    """A read-only view for a single batch of purchase alternatives."""
    a=w['actors'][k];objects=w['objects']
    topics=set();targets=set()
    for i in a['known_objects']:
        x=objects[i]
        if not owns(w,k,i):continue
        topics.add((x['kind'],x['topic']))
        if x['kind']=='equipment' and compatible(x,a):targets.add(x.get('function',{}).get('target'))
    return topics,targets

def willingness(w,k,o,index=None):
    a=w['actors'][k];kind=o['kind']
    if a.get('arrears',0):return 0
    # Protect one quarter of recurring expenses against optional buys.
    free=max(0,w['money'][k]-money_units.expense_reserve_cents(a['finances']['annual_expenses']))
    if not compatible(o,a):return 0
    if index is not None:
        topics,targets=index
        if (kind,o['topic']) in topics or (kind=='equipment' and o.get('function',{}).get('target') in targets):return 0
    else:
        objects=w['objects']
        for i in a['known_objects']:
            x=objects[i]
            if x['kind']!=kind or not owns(w,k,i):continue
            if x['topic']==o['topic'] or (kind=='equipment' and compatible(x,a) and x.get('function',{}).get('target')==o.get('function',{}).get('target')):return 0
    if kind=='equipment':
        preference=a['preferences'].get('work',a['preferences'].get('production',.5))
    else:
        preference=a['preferences'].get({'research_report':'research','creative_work':'create','service_record':'service','maintenance_record':'maintenance'}.get(kind,'learn'),.4)
    return min(free,round(RECIPES.get(kind,(0,0,150))[2]*(.5+preference)))
