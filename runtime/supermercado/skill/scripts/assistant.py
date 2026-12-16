#!/usr/bin/env python3
"""Local deterministic tools. JSON output; no network, no POS writes."""
import argparse,csv,json,sqlite3,uuid,hashlib,sys
from pathlib import Path
from decimal import Decimal as D, ROUND_HALF_UP
from datetime import datetime,timezone
from reglas import MARGEN,round_bai
ROOT=Path(__file__).resolve().parents[1]
def now(): return datetime.now(timezone.utc).isoformat()
def dec(v):
 x=D(str(v));
 if not x.is_finite(): raise ValueError('nonfinite amount')
 return x
def emit(x): print(json.dumps(x,ensure_ascii=False,default=str,indent=2))
def read(p): return json.loads(Path(p).read_text())
def rows(name):
 with (ROOT/'data'/name).open(encoding='utf-8-sig') as f: return list(csv.DictReader(f))
def db(store):
 if not store or not all(c.isascii() and (c.isalnum() or c in '_-') for c in store): raise ValueError('invalid store')
 p=ROOT/'runtime'/store; p.mkdir(parents=True,exist_ok=True)
 c=sqlite3.connect(p/'assistant.sqlite'); c.row_factory=sqlite3.Row
 c.executescript('''CREATE TABLE IF NOT EXISTS mapping(supplier TEXT,code TEXT,product TEXT, evidence TEXT,PRIMARY KEY(supplier,code)); CREATE TABLE IF NOT EXISTS prices(product TEXT PRIMARY KEY,price TEXT,evidence TEXT,updated TEXT); CREATE TABLE IF NOT EXISTS learning(id TEXT PRIMARY KEY,scope TEXT,supplier TEXT,code TEXT,field TEXT,value TEXT,evidence TEXT,status TEXT,created TEXT); CREATE TABLE IF NOT EXISTS tasks(id TEXT PRIMARY KEY,product TEXT,old TEXT,new TEXT,source TEXT,status TEXT,updated TEXT); CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,action TEXT,payload TEXT,created TEXT);'''); return c
def audit(c,action,payload): c.execute('INSERT INTO audit(action,payload,created) VALUES(?,?,?)',(action,json.dumps(payload,ensure_ascii=False),now()))
def query(q,source='historico.csv'):
 q=q.casefold(); return [r for r in rows(source) if q in ' '.join(r.values()).casefold()]
def datekey(r):
 try:return datetime.strptime(r['fecha'],'%d/%m/%Y')
 except ValueError:return datetime.min
def allocate(total,weights):
 total=dec(total); weights=list(map(dec,weights)); s=sum(weights)
 if total<0 or not weights or any(w<0 for w in weights) or s<=0 or total!=total.quantize(D('.01')): raise ValueError('invalid allocation')
 cents=int(total*100); raw=[D(cents)*w/s for w in weights]; out=[int(x) for x in raw]
 for i in sorted(range(len(raw)),key=lambda i:raw[i]-out[i],reverse=True)[:cents-sum(out)]:out[i]+=1
 return [D(x)/100 for x in out]
def calculate(doc):
 # Explicit line net after line discounts, before document discount; explicit line tax amount or cash factor.
 lines=doc['lines']; nets=[dec(x['net']) for x in lines]; discount=dec(doc.get('discount',0));
 if any(n<0 for n in nets) or discount>sum(nets): raise ValueError('returns require separate review')
 shares=allocate(discount,nets) if discount else [D(0)]*len(lines); result=[]
 for x,n,d in zip(lines,nets,shares):
  qty=dec(x['qty']); net=n-d
  if qty<=0: raise ValueError('qty must be positive')
  if ('cash_factor' in x)==('cash_tax' in x): raise ValueError('exactly one explicit cash tax or factor required')
  if x.get('tax_included') and (dec(x.get('cash_factor',1))!=1 or dec(x.get('cash_tax',0))!=0): raise ValueError('double tax')
  factor=dec(x.get('cash_factor',1)); tax=dec(x.get('cash_tax',0))
  if factor<1 or tax<0: raise ValueError('invalid tax')
  cash=net*factor+tax; cost=cash/qty; price=round_bai(cost*MARGEN[x['category']]); result.append(dict(code=x.get('code'),discount=d,net=net,cash=cash,unit_cost=cost,suggested=price,qty=qty))
 return dict(status='draft',lines=result,cash_total=sum(x['cash'] for x in result),net_total=sum(x['net'] for x in result))
def duplicates(p):
 d=read(p); candidates=[]; sid=d.get('supplier_id'); num=d.get('numero');
 for f in (ROOT/'单据').glob('*.json'):
  if f.resolve()==Path(p).resolve() or f.stem.endswith(('_factura','_imgs')):continue
  x=read(f)
  if not sid or x.get('supplier_id')!=sid:continue
  same=x.get('numero')==num; refs=set(map(str,d.get('related_numbers',[]))); linked=str(x.get('numero')) in refs or str(num) in set(map(str,x.get('related_numbers',[])))
  near=x.get('fecha')==d.get('fecha') and x.get('total') is not None and d.get('total') is not None and abs(dec(x['total'])-dec(d['total']))<=1
  if same or linked or near:candidates.append(dict(file=f.name,reason='same_number' if same else 'linked' if linked else 'same_day_amount',kind=x.get('doc_kind')))
 return candidates
def main():
 p=argparse.ArgumentParser(); p.add_argument('--store',default='default'); s=p.add_subparsers(dest='cmd',required=True)
 for name in ['search','reference','products','calculate','duplicates','learn','map','actual','reprice','task','learning-review']:
  a=s.add_parser(name); a.add_argument('value');
  if name in ['learn','map','actual','task','learning-review']:a.add_argument('--confirm',action='store_true')
 s.add_parser('tasks');s.add_parser('rules');a=p.parse_args(); k=a.cmd
 if k=='calculate':return emit(calculate(read(a.value)))
 if k=='duplicates':return emit(duplicates(a.value))
 if k in ['search','reference','products']: 
  if a.store!='default':raise ValueError('legacy CSV belongs to default store only')
  return emit(query(a.value,{'search':'historico.csv','reference':'reference_prices.csv','products':'products.csv'}[k]))
 with db(a.store) as c:
  if k=='tasks':return emit([dict(r) for r in c.execute('SELECT * FROM tasks')])
  if k=='rules':return emit([dict(r) for r in c.execute("SELECT * FROM learning WHERE status='confirmed'")])
  v=read(a.value)
  if k=='learn':
   if v['scope'] not in ['document','supplier_product','supplier','product','category','store','global'] or not v['evidence']:raise ValueError('scope/evidence required')
   if v['scope'] in ['supplier','supplier_product'] and not v.get('supplier'):raise ValueError('supplier required')
   if v['scope']=='supplier_product' and not v.get('code'):raise ValueError('code required')
   i=str(uuid.uuid4());c.execute('INSERT INTO learning VALUES(?,?,?,?,?,?,?,?,?)',(i,v['scope'],v.get('supplier',''),v.get('code',''),v['field'],json.dumps(v['value'],ensure_ascii=False),v['evidence'],'candidate',now()));audit(c,k,v);return emit({'id':i,'status':'candidate'})
  if k=='reprice':
   product=v['product']; new=dec(v['suggested']); cost=dec(v['cost']);
   if new<0 or cost<0:raise ValueError('negative price')
   old=c.execute('SELECT price FROM prices WHERE product=?',(product,)).fetchone(); old=dec(old[0]) if old else None
   priority='unknown_actual' if old is None else 'urgent' if old<cost else 'none' if old==new else 'review';return emit(dict(product=product,actual=old,suggested=new,priority=priority,source=v['source']))
  if not a.confirm:raise ValueError('explicit --confirm required')
  if k=='map':
   if not all(v.get(x) for x in ['supplier','code','product','evidence']):raise ValueError('missing mapping evidence')
   c.execute('INSERT INTO mapping VALUES(?,?,?,?) ON CONFLICT(supplier,code) DO UPDATE SET product=excluded.product,evidence=excluded.evidence',(v['supplier'],v['code'],v['product'],v['evidence']))
  elif k=='actual':
   if dec(v['price'])<0 or not v['evidence']:raise ValueError('invalid actual price')
   c.execute('INSERT OR REPLACE INTO prices VALUES(?,?,?,?)',(v['product'],str(dec(v['price'])),v['evidence'],now()))
  elif k=='learning-review':
   if v['status'] not in ['confirmed','rejected','revoked'] or not v['evidence']:raise ValueError('review evidence required')
   if c.execute('UPDATE learning SET status=? WHERE id=?',(v['status'],v['id'])).rowcount!=1:raise ValueError('unknown rule')
  elif k=='task':
   if v['status'] not in ['pending','pos_done','label_done','completed','deferred']:raise ValueError('invalid status')
   c.execute('INSERT OR REPLACE INTO tasks VALUES(?,?,?,?,?,?,?)',(v['id'],v['product'],str(v.get('old','')),str(dec(v['new'])),v['source'],v['status'],now()))
  audit(c,k,v);emit({'status':'saved','action':k})
if __name__=='__main__':
 try:main()
 except (ValueError,KeyError,ArithmeticError,OSError,sqlite3.Error) as e:print(str(e),file=sys.stderr);sys.exit(2)
