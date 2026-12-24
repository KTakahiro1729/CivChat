from pathlib import Path
import json,csv,collections
from checkpoint_storage import read_bytes
root=Path('run');w=json.loads(read_bytes(root/(root/'LATEST').read_text().strip()/'world.json'))
assert w['period']==56 and not w['request']
out=Path('decade_logs')
reports=[json.load(open(out/f'season-{p:03}.json')) for p in range(17,57)]
base=next(r for r in w['reports'] if r['period']==16)
lines=['# 未来採掘文明史：第5〜14年・10年間実行ログ','',
'第4年末（通算16季）から第14年末（56季）までの40季。外部推論なし。全て実際のエンジン進行結果。第11年から天才プール2%、年22のランダム割当方式。第13年・第14年開始前に実際のログと独立専門家役に基づく改修を投入した。','',
'## 年次推移','',
'|年|成人|未成年|現金中央値(sol)|採掘試行|新規原盤|累計原盤|台数|研究記録読者|創発|効率/容量/信頼|準備/点検|',
'|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|']
rows=[]
for y in range(5,15):
 rs=[r for r in reports if r['year']==y];last=rs[-1];m=[t for r in rs for t in r['mining']];tech=last['mining_program']['tech']
 row=dict(year=y,adult=last['adult_count'],minor=last['minor_count'],median_sol=last['median_sol'],trials=len(m),originals=sum(bool(t.get('original')) for t in m),cumulative=last['physics']['originals'],devices=len(last['mining_program']['devices']),readers=last['physics']['evidence_readers'],innovations=sum(r['decisions'].get('upper',0) for r in rs),efficiency=tech['efficiency'],capacity=tech['capacity'],reliability=tech['reliability'],workflow=tech.get('workflow',0),inspection=tech.get('inspection',0))
 rows.append(row)
 v=list(row.values());lines.append('|'+ '|'.join(map(str,v[:10]))+f'|{v[10]}/{v[11]}/{v[12]}|{v[13]}/{v[14]}|')
with (out/'annual.csv').open('w',newline='',encoding='utf-8-sig') as f:
 c=csv.DictWriter(f,fieldnames=list(rows[0]));c.writeheader();c.writerows(rows)
total=sum(r['trials'] for r in rows);found=sum(r['originals'] for r in rows)
# F-13: every number in the summary line is computed from this run's
# own rows/reports/world; no fixed values from an earlier run.
innovations_total=sum(r['innovations'] for r in rows);last_report=reports[-1]
lines+=['',f'合計：{total}試行、{found}新規原盤、{innovations_total}創発。開始時の原盤{base["physics"]["originals"]}枚・現金中央値{base["median_sol"]} sol・読者{base["physics"]["evidence_readers"]}人。最終時の原盤{rows[-1]["cumulative"]}枚、現金中央値{last_report["median_sol"]} sol、読者{last_report["physics"]["evidence_readers"]}人。','',
'## 季別進行（時点ごとの正本）','',
'|年・季|成人/未成年|中央値(sol)|試行|新規原盤|累計原盤|台数|創発|効率/容量/信頼/準備/点検|','|---|---|---:|---:|---:|---:|---:|---:|---|']
for r in reports:
 t=r['mining_program']['tech'];lines.append(f'|{r["year"]}年{r["season"]}季|{r["adult_count"]}/{r["minor_count"]}|{r["median_sol"]}|{len(r["mining"])}|{sum(bool(x.get("original")) for x in r["mining"])}|{r["physics"]["originals"]}|{len(r["mining_program"]["devices"])}|{r["decisions"].get("upper",0)}|'+ '/'.join(str(t.get(k,0)) for k in ['efficiency','capacity','reliability','workflow','inspection'])+'|')
innov=w['innovations']; states=collections.Counter('成功判定あり' if i.get('state',{}).get('successes',0)>0 else '試行したが成功なし' if i.get('state',{}).get('attempts',0)>0 else '未試行' for i in innov)
lines+=['','## 創発・実装の結果','',f'全{len(innov)}件をエンジンに実装。最終状態：'+ '、'.join(f'{k}{v}件' for k,v in states.items())+'。成功判定は提案された機能の完全実現・社会普及とは同一でない。', '']
for k in ('attempts','successes','failures','joins','objects','sales','interactions','transferred'):
 lines.append(f'- {k}: {sum(i.get("state",{}).get(k,0) for i in innov)}')
lines+=['','全創発の発案本文・本人の境遇・実装ファイル・状態を innovations.json に収録。個々の季の要請は season-*.json と最終セーブ responses を参照。','',
'## 天才プール','']
for y,v in w['genius_allocation'].items():lines.append(f'- {y}年：季別割当 {v["schedule"]}、実割当{len(v["assigned"])}件')
lines+=['', f'最終プール{len(w["genius_pool"])}主体。氏名と職業：']
for k in w['genius_pool']:lines.append(f'- {k} {w["actors"][k]["name"]}（{w["actors"][k].get("occupation") or "組織"}）')
lines+=['','## 採掘技術と専門家レビュー','', (out/'reviews.md').read_text(), '',
'## 読み方・制約','', '- 第5〜10年は改修前の創発頻度方式、第11〜14年は年22件の割当。異なる方式の比較は交絡する。年末の専門家役導入は実際には第12年末からで、第5〜11年は事後確認。','- 第13年から実験ログに管理用の除外確率・必要仕事量を追加。物理核の8法則は不変で、採掘が実現する読みを除外する仕様のため予見精度としては評価しない。','- 条件を変えた試験の物性モデルはまだ定型。着想の実装には共通プリミティブを使用したため、自由な記述の意味すべてを忠実にモデル化したとは言えない。例：貸し器の案の取引プリミティブでは真の返却付き貸出契約が未実装。','- 時点ごとのログは season-*.json を正本とする。最終世界の reports には可変技術辞書の参照共有により古い報告の一部に後の値が混入。最終年末に複製処理を追加したが、古い記録は変更していない。','- 新年に未処理の着想を実装した時点では将来の試行結果は未確定。第14年最終季の創発にも回答済み。','- 金銭・時間・採掘費用の数値は設定に基づくシミュレーション値。']
(out/'innovations.json').write_text(json.dumps(innov,ensure_ascii=False,indent=2))
(out/'paired_comparison.json').write_text(json.dumps([t for t in w['mining_lab']['trials'] if t.get('paired_comparison')],ensure_ascii=False,indent=2))
(out/'mining_trials.json').write_text(json.dumps(w['mining_lab']['trials'],ensure_ascii=False,indent=2))
(out/'genius_allocation.json').write_text(json.dumps(w['genius_allocation'],ensure_ascii=False,indent=2))
(out/'report.md').write_text('\n'.join(lines)+'\n')
print(total,found,states)
