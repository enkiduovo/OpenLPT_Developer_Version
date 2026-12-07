"""Install hardware write watchpoints at the ELF entry of the live Tracer optical model."""
import gdb,json,os
from pathlib import Path
layout=json.loads(Path(os.environ['CHECKPOINT_LAYOUT']).read_text())
log=open(os.environ['CHECKPOINT_EVENTS'],'w',encoding='utf-8',buffering=1)
def emit(kind,**kw):log.write(json.dumps(dict(event=kind,**kw),default=str)+'\n')
def expr(code):
    try:return str(gdb.parse_and_eval(code))
    except Exception as e:return 'unavailable: '+str(e)
def frames(count=28):
    rows=[];frame=gdb.newest_frame()
    while frame is not None and len(rows)<count:
        try:
            frame.select()
            name=frame.name() or '?';sal=frame.find_sal()
            vals={}
            if 'triLinearInterp' in name:
                for k in ('grid_limit','pt_vec','x_d','y_d','z_d'):vals[k]=expr(k)
            rows.append(dict(frame=name,source=sal.symtab.filename if sal and sal.symtab else None,line=sal.line if sal else None,values=vals))
            frame=frame.older()
        except Exception as e:rows.append({'error':str(e)});break
    gdb.newest_frame().select()
    return rows
def read(fmt,addr):
    return gdb.parse_and_eval('*('+fmt+'*)'+hex(addr))
def grid_info(obj):
    n=int(read('int',obj+layout['nz']));dz=float(read('double',obj+layout['dz']))
    if n!=5 or dz!=10:raise ValueError('unexpected nz/dz')
    pointer=int(read('unsigned long',obj+layout['grid_z']))
    grid=[float(read('double',pointer+8*i)) for i in range(5)]
    if grid!=[-20,-10,0,10,20]:raise ValueError('unexpected original grid: '+str(grid))
    return pointer,grid
class Write(gdb.Breakpoint):
    def __init__(self,address,role,ctype):
        self.code='*('+ctype+'*)'+hex(address)
        self.role=role;self.hits=0
        super().__init__(self.code,gdb.BP_WATCHPOINT,wp_class=gdb.WP_WRITE)
    def stop(self):
        self.hits+=1
        emit('grid_write',index=self.role,value=expr(self.code),frames=frames(28),thread=gdb.selected_thread().global_num)
        if self.hits>=3:self.enabled=False
        return False
keepers=[]
class Entry(gdb.Breakpoint):
    def stop(self):
        self.enabled=False
        stack=frames()
        registers={}
        candidates=[]
        for reg in ('rsi','rdi','rcx','rdx'):
            obj=int(gdb.parse_and_eval('$'+reg))
            registers[reg]=hex(obj)
            try:
                p,z=grid_info(obj)
                if all(obj!=row[1] for row in candidates):candidates.append((reg,obj,p,z))
            except (ValueError,gdb.error,OverflowError):pass
        if len(candidates)!=1:
            emit('watch_install_error',detail='unexpected OTF object candidates: '+str(candidates),registers=registers,frames=stack)
            return False
        reg,obj,p,z=candidates[0]
        emit('first_otf',values=dict(object=hex(obj),register=reg,pointer=hex(p),grid=z,dz=10),frames=stack,registers=registers)
        for role,address,kind in [(1,p+8,'double'),(2,p+16,'double'),('vector_data',obj+layout['grid_z'],'unsigned long')]:
            wp=Write(address,role,kind);keepers.append(wp)
            emit('watch_installed',index=role,address=hex(address),initial=expr(wp.code),number=wp.number)
        emit('armed',gdb_info=gdb.execute('info breakpoints',to_string=True))
        return False
class OnImport(gdb.Breakpoint):
    def stop(self):
        self.enabled=False
        pid=gdb.selected_inferior().pid
        rows=[line for line in open('/proc/'+str(pid)+'/maps') if os.environ['CHECKPOINT_MODULE'] in line and line.split()[2]=='00000000']
        if len(rows)!=1:
            emit('watch_install_error',detail='Module zero-offset mappings: '+str(rows));return False
        base=int(rows[0].split('-')[0],16)
        address=base+layout['function_value']
        entry=Entry('*'+hex(address));keepers.append(entry)
        emit('native_entry_resolved',symbol=layout['symbol'],address=hex(address),mapping=rows[0].strip(),instructions=gdb.execute('x/5i '+hex(address),to_string=True))
        return False
class Catch(gdb.Breakpoint):
    def stop(self):
        row=frames()
        interpolation=any('triLinearInterp' in (v.get('frame') or '') for v in row)
        emit('interpolation_throw' if interpolation else 'other_throw',frames=(row if interpolation else row[:8]),thread=gdb.selected_thread().global_num)
        return False
def stopped(e):
    if isinstance(e,gdb.SignalEvent):emit('signal',name=e.stop_signal,frames=frames(32))
def ended(e):emit('inferior_exited',exit_code=getattr(e,'exit_code',None))
gdb.events.stop.connect(stopped);gdb.events.exited.connect(ended)
for cmd in ('set pagination off','set confirm off','set breakpoint pending on','set disable-randomization off','set print thread-events off','set print elements 10','set debuginfod enabled off'):gdb.execute(cmd)
Catch('__cxa_throw');OnImport('PyInit_pyopenlpt')
emit('started')
try:gdb.execute('run')
except gdb.error as e:emit('run_error',detail=str(e))
emit('finished')
