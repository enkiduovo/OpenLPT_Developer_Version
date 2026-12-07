"""Bounded hosted replay of the historical #20 cold-start incident on real Tracer images."""
import hashlib,json,os,re,shlex,shutil,subprocess,sys,time
from pathlib import Path
harness=Path(__file__).resolve().parent
repo=Path(os.environ['CHECKPOINT_REPO']).resolve()
donor=Path(os.environ['LOG_DONOR']).resolve()
scratch=Path(os.environ['RUNNER_TEMP'])/'checkpoint-trace'
out=Path(os.environ['CHECKPOINT_ARTIFACT']).resolve()
build=scratch/'build'
scratch.mkdir(exist_ok=True);out.mkdir(exist_ok=True)
env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1'}
def command(args,cwd=repo):
    return subprocess.check_output(list(map(str,args)),cwd=cwd,text=True,env=env).strip()
def hashfile(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def store(name,value):(out/name).write_text(json.dumps(value,indent=2),encoding='utf-8')
def raw_run(args,cwd,**kw):return subprocess.run(list(map(str,args)),cwd=cwd,check=True,env=env,**kw)
source=command(['git','rev-parse','HEAD'])
assert source=='bab6ead65c686b0b909725971c51017e970b0600'
original_ipr=repo/'src/srcSTB/IPR.cpp'; donor_ipr=donor/'src/srcSTB/IPR.cpp'
assert command(['git','hash-object',original_ipr])=='75cf50c508e17f2f3d626113c7476cd5bab479bb'
assert command(['git','hash-object',donor_ipr])=='1df66e6a70a7fdc18b962301fba35ee325684f82'
fixture=repo/'test/inputs/test_STB'
last=18
files={}
for i in range(1,5):
    images=(fixture/'imgFile'/f'cam{i}ImageNames.txt').read_text().splitlines()
    for image in images[:last+1]:
        rel='test/inputs/test_STB/'+image.strip()
        data=repo/rel
        assert data.is_file() and data.stat().st_size>1024
        blob=command(['git','hash-object',data]);assert command(['git','rev-parse','HEAD:'+rel])==blob
        files[rel]=blob
import pybind11
info={'historical_merge':source,'baseline_ipr':hashfile(original_ipr),'control_ipr':hashfile(donor_ipr),
      'source_fixture_hash':hashfile(fixture/'config.txt'),'object_config_hash':hashfile(fixture/'tracerConfig.txt'),'images':files,
      'python':sys.version,'pybind11':pybind11.__version__,'compiler':command(['c++','--version']).splitlines()[0],
      'glibc':command(['ldd','--version']).splitlines()[0],'kernel':command(['uname','-srv']),
      'cpu':command(['lscpu']),'image_version':os.environ.get('ImageVersion'),'affinity':sorted(os.sched_getaffinity(0)),
      'threads_setting':'0 (original fixture)','frame_range':[0,last],'resume_from_config':False}
store('setup.json',info)
arguments=['cmake','-S',repo,'-B',build,'-G','Unix Makefiles','-DPYOPENLPT=ON','-DCMAKE_BUILD_TYPE=Release','-DCMAKE_POSITION_INDEPENDENT_CODE=ON',
           '-DCMAKE_STRIP=/usr/bin/true','-Dpybind11_DIR='+pybind11.get_cmake_dir(),'-DPython_EXECUTABLE='+sys.executable,
           '-DCMAKE_CXX_COMPILER_LAUNCHER='+sys.executable+';'+str(harness/'compile_trace.py')]
raw_run(arguments,repo)
raw_run(['cmake','--build',build,'--target','pyopenlpt','-j','3'],repo)
module=next(build.glob('pyopenlpt*.so'))
assert '.debug_info' in command(['readelf','-S',module])
cc_data=json.loads((build/'compile_commands.json').read_text())
ipr_cmd=next(row for row in cc_data if Path(row['file'])==original_ipr)
link=shlex.split((build/'CMakeFiles/pyopenlpt.dir/link.txt').read_text())
def runtime(mode):
    rt=scratch/mode;rt.mkdir()
    for leaf in ('openlpt.py','_version.py'):shutil.copy2(repo/leaf,rt/leaf)
    target=rt/module.name
    if mode=='original':
        shutil.copy2(module,target)
    else:
        obj=rt/'IPR.cpp.o';lib=rt/'libIPR.a'
        cmd=shlex.split(ipr_cmd['command']);cmd[cmd.index('-c')+1]=str(donor_ipr);cmd[cmd.index('-o')+1]=str(obj)
        if '-g2' not in cmd:cmd+=['-g2']
        raw_run(cmd,build)
        shutil.copy2(build/'libIPR.a',lib)
        raw_run(['ar','rcs',lib,obj],build)
        assert command(['ar','t',lib],cwd=build).splitlines()==['IPR.cpp.o']
        cmd=list(link);cmd[cmd.index('libIPR.a')]=str(lib);cmd[cmd.index('-o')+1]=str(target)
        raw_run(cmd,build)
    resolved=command([sys.executable,'-c','import pyopenlpt;print(pyopenlpt.__file__)'],cwd=rt)
    assert Path(resolved).resolve()==target
    return rt
orig=runtime('original');fix=runtime('with-log-fix')
store('build.json',{'module':module.name,'original':hashfile(orig/module.name),'control':hashfile(fix/module.name),
                   'source_tree':command(['git','rev-parse','HEAD^{tree}']),'ipr_compile':ipr_cmd['command'],
                   'link_line':link,'flags_added_on_selected_sources':['-g2'],'strip_utility':'/usr/bin/true'})
from layout_helper import make_layout
summary={}
def attempt(label,rt,debug=False,watch=False):
    run=scratch/label;run.mkdir();data=run/'data';data.mkdir()
    for name in ('camFile','imgFile','tracerConfig.txt'):(data/name).symlink_to(fixture/name,target_is_directory=(fixture/name).is_dir())
    original=(fixture/'config.txt').read_text()
    assert original.count('\n0,99\n')==1 and original.count('../../results/test_STB/')==1
    config=data/'config.txt';config.write_text(original.replace('\n0,99\n',f'\n0,{last}\n').replace('../../results/test_STB/','../output/'))
    log=out/(label+'.log');events=out/(label+'-events.jsonl')
    argv=[sys.executable,str(rt/'openlpt.py'),str(config)]
    layout=make_layout(harness,build,rt/module.name,run)
    if debug:
        argv=['gdb','--batch','--nx','--quiet','-x',str(harness/'watch.gdb.py'),'--args',*argv]
    settings={**env,'CHECKPOINT_EVENTS':str(events),'CHECKPOINT_WATCH':'1' if watch else '0','CHECKPOINT_LAYOUT':str(layout),'CHECKPOINT_MODULE':str(rt/module.name)}
    start=time.monotonic()
    with log.open('w') as f:
        result=subprocess.run(argv,cwd=run,env=settings,stdout=f,stderr=subprocess.STDOUT,timeout=420)
    text=log.read_text(errors='replace')
    rows=[json.loads(row) for row in events.read_text().splitlines()] if events.exists() else []
    csv_files={str(p.relative_to(run/'output')):hashfile(p) for p in sorted((run/'output').rglob('*.csv'))}
    idx=f'ConvergeTrack/LongTrackActive_{last}.csv'
    summary[label]={'runtime':'original' if rt==orig else 'with-log-fix','debugger_used':debug,'watch_requested':watch,
                    'process_or_debugger_exit':result.returncode,'seconds':round(time.monotonic()-start,3),
                    'interpolation_text':'TriLinearInterp error' in text,'interpolation_throws':sum(x['event']=='interpolation_throw' for x in rows),
                    'gdb_signals':[x['name'] for x in rows if x['event']=='signal'],'gdb_inferior_exit_codes':[x['exit_code'] for x in rows if x['event']=='inferior_exited'],
                    'watched_z_indices':[x['index'] for x in rows if x['event']=='watch_installed'],'grid_write_events':sum(x['event']=='grid_write' for x in rows),
                    'reported_error_types':[err for err in ('double free','corrupt','Segmentation fault','SIGSEGV','SIGABRT','terminate called','invalid pointer') if err in text],
                    'last_completed_frame_visible':max([-1]+[int(v) for v in re.findall(r'Total time for frame (\d+)',text)]),'wrote_final_tracks':idx in csv_files,'output_sha256':csv_files}
    store('experiments.json',summary)
    print(label,{k:v for k,v in summary[label].items() if k!='output_sha256'},flush=True)
attempt('original-grid-watch',orig,True,True)
attempt('logfix-grid-watch',fix,True,True)
assert command(['git','diff','--name-only','HEAD','--','src','inc','CMakeLists.txt','cmake','test/inputs/test_STB/config.txt'])==''
for label,r in summary.items():
    if r['debugger_used']:
        assert (out/(label+'-events.jsonl')).stat().st_size>100
for label in ('original-grid-watch','logfix-grid-watch'):
    rows=[json.loads(v) for v in (out/(label+'-events.jsonl')).read_text().splitlines()]
    watches={r['index']:r for r in rows if r['event']=='watch_installed'}
    armed=next((r['gdb_info'] for r in rows if r['event']=='armed'),'')
    assert set(watches)=={1,2,'vector_data'},(label,watches)
    assert float(watches[1]['initial'])==-10 and float(watches[2]['initial'])==0,(label,watches)
    assert armed.count('hw watchpoint')>=3,(label,armed)
print('Confirmed three hardware watchpoints on both diagnostic runs.')
