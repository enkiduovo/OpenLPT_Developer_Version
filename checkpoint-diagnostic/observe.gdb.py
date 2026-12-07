"""GDB observer for a short genuine Tracer run, with no changes to scientific code."""
import gdb,os,json
log=open(os.environ['CHECKPOINT_EVENTS'],'w',encoding='utf-8',buffering=1)
def emit(event,**data):
    log.write(json.dumps(dict(event=event,**data),default=str)+'\n')
def expr(code):
    try:return str(gdb.parse_and_eval(code))
    except Exception as e:return 'unavailable: '+str(e)
def inspect_frames(maximum=25):
    frame=gdb.newest_frame()
    rows=[]
    while frame is not None and len(rows)<maximum:
        try:
            frame.select()
            name=frame.name() or '?'
            sal=frame.find_sal()
            variables={}
            keys=[]
            if 'triLinearInterp' in name:keys=['grid_limit','pt_vec','x_0','x_1','y_0','y_1','z_0','z_1','x','y','z','x_d','y_d','z_d']
            if 'OTF::getOTFParam' in name:keys=['this','cam_id','x_id','y_id','z_id','pt3d_z','this->_param.nz','this->_param.dz','this->_param.grid_z','grid_limit']
            if 'STB::' in name:keys+=['frame_id']
            for k in keys:variables[k]=expr(k)
            rows.append({'frame':name,'source':sal.symtab.filename if sal and sal.symtab else None,'line':sal.line if sal else None,'values':variables})
            frame=frame.older()
        except Exception as e:
            rows.append({'inspection_error':str(e)});break
    if rows:gdb.newest_frame().select()
    return rows
def tri_in(rows):return any('triLinearInterp' in (r.get('frame') or '') for r in rows)
class Throw(gdb.Breakpoint):
    def stop(self):
        rows=inspect_frames()
        if tri_in(rows):
            emit('interpolation_throw',thread=gdb.selected_thread().global_num,frames=rows)
        else:
            emit('other_throw',frames=rows[:5])
        return False
class GridWrite(gdb.Breakpoint):
    def __init__(self,address,index):
        super().__init__('*((double*)'+hex(address)+')',gdb.BP_WATCHPOINT,wp_class=gdb.WP_WRITE,internal=False)
        self.index=index
        self.address=address
        self.hits=0
    def stop(self):
        self.hits+=1
        value=expr('*((double*)'+hex(self.address)+')')
        emit('grid_write',index=self.index,address=hex(self.address),value=value,thread=gdb.selected_thread().global_num,frames=inspect_frames(18))
        if self.hits>=3:self.enabled=False
        return False
class FirstOTF(gdb.Breakpoint):
    def stop(self):
        self.enabled=False
        values={v:expr(v) for v in ['this','this->_param.nz','this->_param.dz','this->_param.grid_z','cam_id']}
        emit('first_otf',thread=gdb.selected_thread().global_num,values=values)
        if os.environ.get('CHECKPOINT_WATCH')=='1':
            try:
                addr=int(gdb.parse_and_eval('(unsigned long)this->_param.grid_z._M_impl._M_start'))
                n=int(gdb.parse_and_eval('this->_param.nz'))
                if n!=5 or not addr:raise ValueError('unexpected grid '+str(values))
                for i in (1,2):
                    a=addr+8*i
                    bp=GridWrite(a,i)
                    emit('watch_installed',index=i,address=hex(a),initial=expr('*((double*)'+hex(a)+')'),number=bp.number)
            except Exception as e:
                emit('watch_install_error',detail=str(e))
        return False
def stopped(e):
    if isinstance(e,gdb.SignalEvent):
        emit('signal',name=e.stop_signal,thread=gdb.selected_thread().global_num,frames=inspect_frames(35))
        print('STOPPED ON SIGNAL',e.stop_signal,flush=True)
def exited(e):emit('inferior_exited',exit_code=getattr(e,'exit_code',None))
gdb.events.stop.connect(stopped);gdb.events.exited.connect(exited)
for command in ['set pagination off','set confirm off','set breakpoint pending on','set disable-randomization off','set print thread-events off','set print elements 12','set print frame-arguments scalars','set debuginfod enabled off']:
    gdb.execute(command)
Throw('__cxa_throw')
FirstOTF('OTF::getOTFParam')
emit('started',watch_requested=os.environ.get('CHECKPOINT_WATCH'))
try:gdb.execute('run')
except gdb.error as e:emit('run_error',detail=str(e))
if gdb.selected_thread() is not None:
    print(gdb.execute('thread apply all bt 15',to_string=True))
emit('gdb_finished')
