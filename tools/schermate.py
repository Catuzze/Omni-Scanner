"""Run from the project root with PYTHONPATH=.:tests and SCANNER_LANG=it or en."""
import os
import finestra as f,tempfile,pytest
from pathlib import Path
from types import SimpleNamespace
from test_backend_e2e import demo_read
a=f.make_app(SimpleNamespace(mktemp=lambda n:tempfile.mkdtemp()),"README")
ctx=f.open_window(Path(tempfile.mkdtemp()),pytest.MonkeyPatch(),1440,940)
out=Path('docs/img')
out.mkdir(parents=True,exist_ok=True)
def save(n):
 f.spin(.55)
 assert ctx.win.grabWindow().save(str(out/(n+('-en' if os.getenv('SCANNER_LANG')=='en' else '')+'.png')))
try:
 m=ctx.backend
 f.go(ctx,2)
 demo_read(m,'0-based','0')
 save('modbus')
 f.go(ctx,3)
 from test_valori_non_finiti import fields
 for i,value in enumerate([99,101,102]):
  fields(m,address=str(i),high="100")
  m.addMonitorRow()
  row=m.monitorRows.get(i)["key"]
  m._apply_monitor_sample(row,[value],m._monitor_conf[row])
 save('monitor')
 b=m.bacnet
 b.setField('demo','true')
 b.setField('whoWait','0.5')
 b.start()
 assert f.until(lambda:b.running and b.demo)
 b.discover()
 assert f.until(lambda:not b.discovering and b.devices.count>0)
 f.go(ctx,ctx.win.property('pageBacnetExplore'))
 b.selectNode('obj:1001:trend-log,1')
 assert f.until(lambda:len(b.trendSeries)==1)
 ctx.theme.dark=False
 save('bacnet')
 ctx.theme.dark=True
 f.go(ctx,0)
 save('panoramica')
finally:f.close_window(ctx)
