import pathlib, subprocess, sys
root=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'scripts'))
import reglas
assert reglas.precio_sugerido(1000, ya_con_iva=True)==1500
try: reglas.precio_sugerido(1000)
except ValueError: pass
else: raise AssertionError('missing IVA accepted')
subprocess.run([sys.executable,str(root/'scripts/reglas.py')],check=True)
for p in sorted((root/'单据').glob('*.json')):
 if p.stem.endswith(('_factura','_imgs')): continue
 f=p.with_name(p.stem+'_factura.json')
 if f.exists():
  r=subprocess.run([sys.executable,str(root/'scripts/check.py'),'--quiet','--factura',str(f),'--record',str(p)])
  print(p.name,r.returncode)
  if r.returncode: sys.exit(r.returncode)
