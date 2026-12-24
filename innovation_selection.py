"""Engine-owned, replayable variation at the semantic gate (version 1)."""
from copy import deepcopy
import hashlib
import json
import re
import unicodedata

COUNT = 3
STREAMS = ('opportunity', 'materials', 'selection')
PROPOSE = ('engine_materials は発案時点で無作為抽出された本人の経験・知識等。'
           'それらの偶然の組み合わせを起点に、異なる着想候補を3件挙げる。'
           '1件目は本人が最も試しそうな候補。残りは探索候補であり、優劣で選別しない。'
           '些細なものや失敗、着想なし（no_idea）も候補にできる。'
           '無理に因果や意味を捏造せず、実行規則や成否はまだ決めない。'
           '後からエンジンが抽選するため、候補を自分で確定しない。')
COMPILE = ('selected_candidate はエンジンが確定した着想。別の着想への置換は禁止。'
           '実践条件・費用・効果を検討し、試行可能なら規則を与える。'
           '有益性や将来の成功が未観測というだけで記録専用にしない。'
           '着想なしなら指定の defer を返す。')

def configure(w, randomness=30, salts=None):
    if not w.get('emergence_version'):
        raise ValueError('random innovation selection requires cumulative emergence')
    if type(randomness) is not int or not 0 <= randomness <= 100:
        raise ValueError('innovation randomness must be 0..100')
    salts = dict(salts or {})
    if set(salts)-set(STREAMS) or any(type(x) is not int for x in salts.values()):
        raise ValueError('invalid innovation stream salt')
    w['innovation_selection'] = dict(version=1, randomness=randomness, salts=salts)

def enabled(w):
    return w.get('innovation_selection', {}).get('version') == 1

def key(w, stream, ident):
    cfg=w['innovation_selection']
    return f'innovation-selection:v1:{stream}:{cfg["salts"].get(stream,0)}:{ident}'

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()

def materials(w, api, rid, view):
    """A bounded pool of actually known items; no synthetic topics or moral quotas."""
    pool=[]
    life=view.get('life',{})
    sources=(('memory',view.get('memories',[])),('knowledge',view.get('knowledge',[])),
             ('object',view.get('known_objects',[])),('belief',life.get('belief_details',[])),
             ('life_memory',life.get('recent',[])),('contact',view.get('collective_context',{}).get('known_contacts',[])),
             ('affect',view.get('affect_records',[])),('phenomenon',view.get('phenomena',[])),('concept',view.get('known_concepts',[])),('artifact',view.get('functional_artifacts',[])))
    for kind,items in sources:
        for item in items:
            pool.append(dict(kind=kind,value=item))
    # Sample from a stable source order, deduplicating only for the draw.
    unique={digest(x):x for x in pool}
    r=api.rng(w,key(w,'materials',rid))
    pool=list(unique.values())
    return deepcopy(r.sample(pool,min(3,len(pool))))

def active(q):
    return 'engine_materials' in q['view']

def validate_candidates(rows):
    if not isinstance(rows,list) or len(rows)!=COUNT:
        raise ValueError(f'exactly {COUNT} candidates required')
    for row in rows:
        if not isinstance(row,dict) or set(row) not in ({'name','idea','circumstances'},{'no_idea'}):
            raise ValueError('candidate must be an idea or no_idea')
        if not all(isinstance(v,str) and v.strip() and len(v)<=4000 for v in row.values()):
            raise ValueError('candidate text required (max 4000 chars per field)')
    # No redundant copies to influence the draw. Multiple distinct no-idea
    # descriptions remain legitimate (including an entirely unsuccessful gate).
    if len({digest(row) for row in rows})!=COUNT:
        raise ValueError('duplicate candidates')
    # Exact-hash equality is not enough (E7): candidates whose idea text is
    # the same modulo notation (character width, case, whitespace and
    # punctuation) are the same candidate wearing a different label, so
    # they are rejected as duplicates too. Deeper semantic equivalence
    # cannot be decided mechanically; that part stays with the PROPOSE
    # instruction to offer genuinely different candidates.
    if len({_idea_key(row) for row in rows})!=COUNT:
        raise ValueError('duplicate candidates')

def _idea_key(row):
    text=row.get('idea',row.get('no_idea',''))
    text=unicodedata.normalize('NFKC',text).casefold()
    # Only notation that carries no meaning is folded away:
    # whitespace and sentence punctuation (review 41). Operator and
    # symbol characters are meaning-bearing, so they stay in the
    # key: 'A+B' and 'A-B' are different ideas and must not collide
    # as duplicates, while 'Try it!' and 'try it' still do.
    return re.sub(r"[\s。、.,!！?？:;：；・…_\"'“”‘’()（）\[\]【】「」『』]+",'',text)

def choose(w,api,q,rows):
    validate_candidates(rows)
    frozen=q['view']['engine_materials']
    # Policy is captured at the origin; later branching cannot reroll a held idea.
    r=api.rng(w,frozen['selection_key'])
    # randomness is the probability of a uniform draw over all COUNT
    # candidates (the flag's declared meaning: 'uniform candidate selection
    # percentage'), NOT the probability of deviating from the preferred
    # candidate (E8). A uniform draw still lands on index 0 with
    # probability 1/COUNT, so a non-preferred candidate is actually
    # selected with probability randomness*(COUNT-1)/COUNT
    # (e.g. randomness=30 selects a non-preferred candidate 20% of the
    # time). Read randomness accordingly in analyses.
    explore=r.randrange(100)<frozen['randomness']
    index=r.randrange(COUNT) if explore else 0
    return dict(version=1,candidates=deepcopy(rows),selected_index=index,
                mode='uniform' if explore else 'preferred',sha256=digest(rows))

def selected(q):
    s=q.get('candidate_selection')
    return s['candidates'][s['selected_index']] if s else None

def check_answer(q,answer):
    if not active(q):return
    candidate=selected(q)
    if candidate is None:raise ValueError('submit candidates before implementation: '+q['id'])
    if 'no_idea' in candidate:
        if answer!={'defer':candidate['no_idea']}:raise ValueError('selected no-idea must be preserved')
    elif answer.get('answer')!=candidate or 'defer' in answer:
        raise ValueError('answer must preserve engine-selected candidate: '+q['id'])
