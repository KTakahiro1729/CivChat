"""v4.0 reference social engine; standard library only."""
import argparse, json, random, math, hashlib
from pathlib import Path
BASE=Path(__file__).parent

def read(p): return json.loads(Path(p).read_text())
def save(p,x): Path(p).write_text(json.dumps(x,ensure_ascii=False,indent=2))
def clamp(x): return max(0,min(1,x))
def rng(seed,key): return random.Random(int.from_bytes(hashlib.sha256(f'{seed}:{key}'.encode()).digest()[:8],'big'))
# name, base probability, hours, cost as fraction of quarterly receipts, skill, output rate per hour
LIB={
'work':(.98,440,0,'work',.1),'family':(.95,100,.015,'care',.12),'social':(.8,45,.012,'social',.15),'rest':(.9,100,.008,'care',.1),'learn':(.55,65,.012,'learn',.05),'create':(.55,100,.02,'create',.035),'research':(.65,140,.025,'research',.04),'trade':(.8,160,.04,'trade',.25),'care':(.7,65,.02,'care',.15),'civic':(.45,60,.01,'social',.08),'travel':(.35,80,.035,'social',.025),'save':(.7,2,0,'trade',1),'production':(.98,440,0,'work',.4),'investment':(.55,120,.06,'trade',.04),'service':(.85,200,.035,'care',.2),'negotiation':(.7,80,.01,'social',.1),'training':(.7,90,.02,'learn',.08),'publication':(.55,90,.02,'create',.04),'maintenance':(.9,90,.025,'work',.1),'aid':(.6,80,.025,'care',.1)}
SPECIAL={'01':['research','learn'],'02':['research','create'],'03':['trade','learn'],'04':['care','learn'],'05':['create','civic'],'06':['trade','create'],'07':['civic','learn'],'08':['create','learn'],'17':['maintenance','learn'],'18':['create','care'],'19':['learn','create'],'20':['trade','travel'],'09':['maintenance','investment'],'10':['research','publication'],'11':['service','investment'],'12':['investment','negotiation'],'13':['service','investment'],'14':['negotiation','service'],'15':['trade','negotiation'],'16':['aid','training']}

def initial(seed):
 w=read(BASE/'initial_checkpoint/world.json'); w.update(protocol='4.0',seed=str(seed),year=0,quarter=0,requests=[],extensions={},history=[],phase='ready'); w.pop('year1_preparation',None)
 for k,a in w['actors'].items():
  r=rng(seed,'profile:'+k); org=a['type']=='organization'; special=SPECIAL.get(k,['learn','trade' if any(x in a.get('occupation','') for x in ['商','店','行商']) else 'care']); a['preferences']={x:round(r.uniform(.25,.65),3) for x in LIB}; a['skills']={x:round(r.uniform(.3,.7),3) for x in ['work','care','social','learn','create','research','trade']}; a['skills']['work']=.7
  for x in special: a['preferences'][x]=.85; a['skills'][LIB[x][3]]=.65
  a['special']=special; a['habits']={}; a['projects']={}; a['memories']=[]; a['mood']=.5; a['known_extensions']=[]; a['unmet']=0; a['arrears']=0
 w['relations']={}
 for l in w['links']:
  for x,y in [(l['a'],l['b']),(l['b'],l['a'])]: w['relations'][x+':'+y]=.65
 return w

def alive(a): return a.get('alive',a.get('active',True))
def step(w):
 y,q=w['year']+1,w['quarter']+1; key=f'{y}:{q}'; r=rng(w['seed'],key); events=[]; actors=w['actors'];
 if q==1:
  main=[k for k in w['main_ids'] if alive(actors[k])]; pool=[k for k,a in actors.items() if k not in main and alive(a)]; main+=r.sample(pool,min(20-len(main),len(pool))); w['main_ids']=main
  rel=sorted({s for k in main for s in w['related_candidates'].get(k,[]) if s not in main and alive(actors[s])}); ind=[k for k in pool if k not in main and k.startswith('I')]; subs=r.sample(rel,min(3,len(rel)))+r.sample(ind,min(2,len(ind))); extra=[k for k in pool if k not in main+subs]; subs+=r.sample(extra,min(5-len(subs),len(extra))); w['sub_ids']=subs
 active=w['main_ids']+w['sub_ids']; order=[k for k,a in actors.items() if alive(a)]; r.shuffle(order)
 for k in order:
  a=actors[k]; f=a['finances']; org=a['type']=='organization'; detailed=k in active; hours=900 if not org else 1800; income=f['annual_receipts']/4; expense=f['annual_expenses']/4; f['cash']+=income; paid=min(f['cash'],expense); f['cash']-=paid; a['arrears']+=expense-paid
  choices=(['production','maintenance','negotiation'] if org else ['work','family','social','rest'])+a['special']; choices=list(dict.fromkeys(choices));
  if not detailed: choices=choices[:2]
  choices+=a['known_extensions'] if detailed else []
  for name in choices:
   ext=w['extensions'].get(name); base=ext['base'] if ext else name; p,h,c,skill,rate=LIB[base]; p=clamp(p+.35*(a['preferences'][base]-.5)+.15*a['habits'].get(name,0)+.1*(a['mood']-.5)); u=r.random(); cost=round(income*c,2); amount=min(h,hours)
   if u>=p or amount<=0 or cost>f['cash']: continue
   hours-=amount; f['cash']-=cost; ps=clamp(.25+.65*a['skills'][skill]); n=max(1,round(amount*rate)); successes=sum(r.random()<ps for _ in range(n)); reward=successes/n; a['skills'][skill]=clamp(a['skills'][skill]+.005*reward); a['habits'][name]=clamp(a['habits'].get(name,0)*.9+.1); a['mood']=clamp(.85*a['mood']+.15*reward); a['preferences'][base]=clamp(a['preferences'][base]+.015*(reward-.5)); a['unmet']=max(0,a['unmet']+(reward<.4)-(reward>.7));
   e={'actor':k,'activity':name,'hours':amount,'cost':cost,'attempts':n,'successes':successes,'p':round(p,4),'ps':round(ps,4)}
   if base in ['research','create','investment','learn','training','publication']:
    pr=a['projects'].setdefault(name,{'progress':0,'completed':0}); pr['progress']+=successes; done,pr['progress']=divmod(pr['progress'],12); pr['completed']+=done; e['milestones']=done
   if base in ['social','negotiation','trade','family','aid','civic']:
    peers=[j for j in order if j!=k and actors[j]['location']==a['location']];
    if peers:
     j=r.choices(peers,weights=[.2+w['relations'].get(k+':'+j,0) for j in peers])[0]; b=actors[j]; accept=clamp(.35+.4*w['relations'].get(j+':'+k,.3)+.2*b['preferences'].get(base,.5)); accepted=r.random()<accept; e.update(peer=j,accepted=accepted,accept_p=round(accept,4));
     for x,z in [(k,j),(j,k)]: w['relations'][x+':'+z]=clamp(w['relations'].get(x+':'+z,.3)+(.025 if accepted else -.01))
     if accepted and a['known_extensions'] and r.random()<.2:
      extid=r.choice(a['known_extensions']);
      if extid not in b['known_extensions']: b['known_extensions'].append(extid); e['transmitted']=extid
   events.append(e)
   if detailed and (reward<.25 or e.get('milestones',0)): a['memories']=(a['memories']+[{'time':key,**e}])[-20:]
  if detailed and r.random()<min(.35,.10+.025*a['unmet']):
   w['requests'].append({'id':key+':'+k,'actor':k,'time':key,'status':'pending','reason':'exploration_or_unmet','view':{'profile':a['profile'],'preferences':a['preferences'].copy(),'cash':f['cash'],'knowledge':a['knowledge'][:],'memories':a['memories'][-5:],'known_extensions':a['known_extensions'][:]}})
  for name in list(a['habits']): a['habits'][name]*=.99
  f['cash']=round(f['cash'],2)
 for reg in w['regions'].values():
  pop=reg['population']; reg['population']+=round(pop*(reg['birth_rate_per_thousand']-reg['death_rate_per_thousand'])/4000); reg['cost_index']=round(reg['cost_index']*math.exp(r.gauss(.002,.015)),3)
 if q==4:
  for a in actors.values():
   if a['type']=='person' and alive(a):
    a['age']+=1; a['alive']=r.random()>=min(.35,.004+max(0,a['age']-45)**2*.000065)
  w['year']+=1; w['quarter']=0
 else: w['quarter']=q
 w['history'].append({'time':key,'events':events,'population':sum(x['population'] for x in w['regions'].values()),'active':active}); return events

def register(w,proposal):
 req=next(x for x in w['requests'] if x['id']==proposal['request'] and x['status']=='pending'); name=proposal['name']; base=proposal['base']; assert isinstance(name,str) and 0<len(name)<=80 and name not in LIB and name not in w['extensions']; assert base in LIB; w['extensions'][name]={'base':base,'origin':req['actor'],'description':str(proposal.get('description',''))[:500]}; w['actors'][req['actor']]['known_extensions'].append(name); req['status']='registered'

def main():
 p=argparse.ArgumentParser(); p.add_argument('--state',default='world_v4.json'); p.add_argument('--seed',default='40001'); p.add_argument('--years',type=int,default=1); p.add_argument('--proposal'); p.add_argument('--pause',action='store_true'); args=p.parse_args(); path=Path(args.state); w=read(path) if path.exists() else initial(args.seed)
 if args.proposal: register(w,read(args.proposal))
 for _ in range(args.years*4):
  before=len(w['requests']); step(w)
  if args.pause and len(w['requests'])>before: break
 save(path,w); save(path.with_suffix('.requests.json'),[x for x in w['requests'] if x['status']=='pending']); print(w['year'],w['quarter'],len(w['history']),sum(len(x['events']) for x in w['history']),len(w['requests']))
if __name__=='__main__': main()
