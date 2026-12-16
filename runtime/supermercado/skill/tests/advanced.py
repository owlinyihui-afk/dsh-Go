import sys, pathlib, tempfile, json, subprocess
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]/'scripts'))
from assistant import *
assert allocate('0.05',[1,1,1])==[D('.02'),D('.02'),D('.01')]
x=calculate({'discount':'10','lines':[{'net':100,'qty':2,'category':'normal','cash_factor':'1.21'},{'net':100,'qty':1,'category':'lacteo','cash_factor':'1.105'}]})
assert x['net_total']==190 and x['cash_total']==D('219.925')
for line in [{'net':100,'qty':1,'category':'normal'},{'net':100,'qty':1,'category':'normal','cash_factor':1.21,'tax_included':True}]:
 try:calculate({'lines':[line]})
 except ValueError:pass
 else:raise AssertionError('unsafe input accepted')
with tempfile.TemporaryDirectory() as t:
 import assistant
 assistant.ROOT=pathlib.Path(t)
 with assistant.db('a') as c:c.execute("INSERT INTO prices VALUES('p','100','test','now')")
 with assistant.db('b') as c:assert c.execute('SELECT count(*) FROM prices').fetchone()[0]==0
 with assistant.db('a') as c:assert c.execute('SELECT price FROM prices').fetchone()[0]=='100'
print('advanced tests passed: allocation, mixed factors, missing tax, double tax, store isolation')
