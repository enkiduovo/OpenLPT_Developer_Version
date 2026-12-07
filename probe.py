"""Standalone public-fixture detector experiment. It only edits source copies in the diagnostic work directory.

python detector_stages.py --repo . --out /path/to/outputs --work /path/to/scratch [--build /path/to/an/existing/cmake/build]
Both path arguments are private new experiment folders. Copy the output folder as the artifact.
"""
import argparse,hashlib,json,os,platform,re,shlex,subprocess,sys
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--repo',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--work',type=Path,required=True);p.add_argument('--build',type=Path);p.add_argument('--image',type=Path);args=p.parse_args()
repo=args.repo.resolve();work=args.work.resolve();out=args.out.resolve();out.mkdir(parents=True,exist_ok=True);work.mkdir(parents=True,exist_ok=True);build=args.build.resolve() if args.build else work/'build'
image=(args.image or repo/'test/inputs/test_STB_Bubble/imgFile/cam1/img00001.tif').resolve();assert image.stat().st_size>1000
env={**os.environ,'TMPDIR':str(work),'OPENLPT_DETECTOR_STAGE_DIR':str(out)}
def run(argv,cwd=work):subprocess.run(argv,cwd=cwd,env=env,check=True)
if not args.build:
    bind=subprocess.check_output([sys.executable,'-m','pybind11','--cmakedir'],text=True).strip()
    run(['cmake','-S',str(repo),'-B',str(build),'-G','Unix Makefiles','-DPYOPENLPT=ON','-DCMAKE_BUILD_TYPE=Release','-DCMAKE_POSITION_INDEPENDENT_CODE=ON',f'-Dpybind11_DIR={bind}',f'-DPython_EXECUTABLE={sys.executable}']);run(['cmake','--build',str(build),'--target','OpenLPT','-j','4'])
cmds=json.loads((build/'compile_commands.json').read_text());cm=build/'CMakeFiles/OpenLPT.dir/link.txt';link=shlex.split(cm.read_text());libs=[x for x in link[link.index('-o')+2:] if (build/x).is_file()]
def replace(src,target,new):
    if src.count(target)!=1:raise RuntimeError(f'Expected one occurrence of {target!r}, got {src.count(target)}')
    return src.replace(target,new,1)
header='''#include <fstream>
#include <cstdlib>
#include <string>
template <class A> void saveStage(const char* name, const A& a) {
 std::ofstream f(std::string(std::getenv("OPENLPT_DETECTOR_STAGE_DIR"))+"/"+name, std::ios::binary);
 f.exceptions(std::ios::failbit|std::ios::badbit);
 f.write(reinterpret_cast<const char*>(a.data()),static_cast<std::streamsize>(a.numel())*sizeof(*a.data()));
}
'''
paths={'CircleIdentifier.cpp':repo/'src/srcObject/CircleIdentifier.cpp','chaccum.cpp':repo/'src/srcObject/BubbleCenterAndSizeByCircle/chaccum.cpp'}
for name,path in paths.items():
    src=path.read_text();src=header+src
    if name=='chaccum.cpp':
        steps=[('            pad[0] = 1.0;\n            pad[1] = 1.0;\n            if ((A.size(0) == 0) || (A.size(1) == 0)) {\n                Gx.set_size','saveStage("02-normalized.f32",A);'),('            gradientImg.set_size(csz_idx_0, csz_idx_1);','saveStage("03-gx.f32",Gx); saveStage("04-gy.f32",Gy);'),('            edgeThresh = multithresh(a);','saveStage("05-gradient.f32",gradientImg);'),('            eml_find(inside, xckeep, yckeep);','saveStage("06-edge.u8",inside);'),('                    lnR[k] = std::log(lnR[k]);',''),('                b_r = lnR[0];','saveStage("07-log-radii.f64",lnR);'),('            pad[0] = 1.0;\n            pad[1] = lnR.size(1);','saveStage("08-phase.f64",lnR);'),('            csz_idx_1 = x.size(1);\n            for (i = 0; i < csz_idx_1; i++) {\n                Opca[i] = x[i];','saveStage("09-sincos.c128",x);'),('            xcStep = std::floor','saveStage("10-vote-weights.c128",Opca);')]
        for target,obs in steps:
            if obs:src=replace(src,target,obs+'\n'+target)
    else:
        steps=[('  coder::chaccum(img,','saveStage("01-input.u8",img);'),('  continuePropagation = false;\n  nrows = 0;','saveStage("11-accumulator.c128",accumMatrix);'),('          absx = std::abs(1.0 - sense);','saveStage("12-median-amplitude.f64",Hd);'),('          np.ImageSize[0] = Hd.size(0);','saveStage("13-hmax.f64",Hd);'),('  std::vector<double> metric_out(n_center);','saveStage("15-centers.f64",centers); saveStage("16-radii.f64",radii); saveStage("17-metrics.f64",metrics);')]
        for target,obs in steps:src=replace(src,target,obs+'\n'+target)
    (work/name).write_text(src)
main=r'''#include "CircleIdentifier.h"
#include "ImageIO.h"
#include <iostream>
#include <fstream>
#include <iomanip>
int main(int argc,char**argv){
 if(argc!=4) return 2;omp_set_dynamic(0);omp_set_max_active_levels(3);omp_set_num_threads(4);
 ImageIO reader; reader.loadImgPath("",argv[1]);auto im=reader.loadImg(0);
 if(im.getDimRow()!=1024||im.getDimCol()!=1024)return 3;
 // Exact top-right production tile for the first camera of four and radius range 2..30.
 auto roi=im.crop(0,801,735,1024);
 std::vector<Pt2D> centers;std::vector<double> radii,metrics;
 // Match the normal nested (camera, tile, generated array operation) execution levels.
 #pragma omp parallel num_threads(4)
 {if(omp_get_thread_num()==0){
  #pragma omp parallel num_threads(4)
  {if(omp_get_thread_num()==1){CircleIdentifier id(roi);metrics=id.BubbleCenterAndSizeByCircle(centers,radii,2,30,0.9);}}
 }}
 std::ofstream f(argv[2]);f<<"x,y,r,metric\n"<<std::setprecision(17);for(size_t i=0;i<centers.size();++i)f<<735+centers[i][0]<<','<<centers[i][1]<<','<<radii[i]<<','<<metrics[i]<<'\n';
 std::ofstream raw(argv[3],std::ios::binary);raw.write(reinterpret_cast<const char*>(roi.data()),roi.getDimRow()*roi.getDimCol()*sizeof(double));
}''';(work/'stage_main.cpp').write_text(main)

# Compile only the Hough accumulator again in each arm. The image loader, caller,
# remaining detector objects, OpenMP settings, and final linker are identical.
import csv,shutil
refs=json.loads((Path(__file__).resolve().parent/'reference.json').read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
assert sha(image)==refs['hosted']['input']
assert {k:sha(v) for k,v in paths.items()}==refs['hosted']['sources']
required={'libImageIO.a','libCircleIdentifier.a','libObjectInfo.a','libmyMath.a'}
assert required.issubset({Path(x).name for x in libs}),libs
def compile_one(src,base,obj,flags=(),compiler=None):
    pick=next(z for z in cmds if Path(z['file']).name==base)
    cmd=shlex.split(pick['command'])
    if compiler:cmd[0]=compiler
    cmd[cmd.index('-o')+1]=str(obj);cmd[cmd.index('-c')+1]=str(src)
    cmd+=list(flags)
    subprocess.run(cmd,cwd=pick['directory'],check=True)
    return cmd
def info(args):return subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,check=True).stdout
shared=[]
for name,original in [('stage_main.cpp','main.cpp'),('CircleIdentifier.cpp','CircleIdentifier.cpp')]:
    obj=work/(name+'.o');compile_one(work/name,original,obj);shared.append(str(obj))
lst=work/'image-list.txt';lst.write_text(str(image)+'\n')
base_cc=shlex.split(next(z for z in cmds if Path(z['file']).name=='chaccum.cpp')['command'])[0]
features=Path('/proc/cpuinfo').read_text()
arms=[('default',base_cc,[]),('contract-off',base_cc,['-ffp-contract=off']),('contract-fast',base_cc,['-ffp-contract=fast'])]
if all(flag in features.split() for flag in ('fma','avx2','bmi2')):
    controlled=['-march=x86-64-v3','-mtune=generic','-ffp-contract=fast']
    arms.append(('system-gcc-v3-fast',base_cc,controlled))
    for name in ['g++-13','g++-14','g++-12','g++-11']:
        other=shutil.which(name)
        if other and info([other,'-dumpfullversion']).strip()!=info([base_cc,'-dumpfullversion']).strip():
            arms.append(('alternate-gcc-v3-fast',other,controlled));break
report={'source_commit':info(['git','-C',str(repo),'rev-parse','HEAD']).strip(),'input_sha256':sha(image),'source_sha256':refs['hosted']['sources'],'shared_objects':{Path(v).name:sha(Path(v)) for v in shared},'affinity':sorted(os.sched_getaffinity(0)),'host':platform.uname()._asdict(),'cpu':info(['lscpu']),'libc':info(['ldd','--version']),'arms':{}}
assert report['source_commit']=='d45cbccf7430300937df911700beafdc0eddc829'
for name,cc,flags in arms:
    raw=work/name;raw.mkdir()
    obj=raw/'chaccum.o'
    cmd=compile_one(work/'chaccum.cpp','chaccum.cpp',obj,flags,cc)
    assert '-O3' in cmd and (not flags or cmd[-len(flags):]==flags)
    exe=raw/'detector';run([link[0],'-fopenmp',*shared,str(obj),'-o',str(exe),*libs],build)
    arm_env={**env,'OPENLPT_DETECTOR_STAGE_DIR':str(raw)}
    subprocess.run([str(exe),str(lst),str(raw/'centers.csv'),str(raw/'00-decoded-roi.f64')],env=arm_env,check=True)
    hashes={f:sha(raw/f) for f in refs['hosted']['hashes']}
    assert len(hashes)==18 and hashes['01-input.u8']==refs['hosted']['hashes']['01-input.u8']
    comparisons={k:[f for f,h in ref['hashes'].items() if hashes[f]!=h] for k,ref in refs.items()}
    if name!='default':comparisons['this_default']=[f for f,h in report['arms']['default']['hashes'].items() if hashes[f]!=h]
    with (raw/'centers.csv').open() as table:rows=[{k:float(v) for k,v in row.items()} for row in csv.DictReader(table)]
    target=min(rows,key=lambda v:(v['x']-886.57)**2+(v['y']-44.88)**2)
    asm=info(['objdump','-d',str(obj)])
    fused=len(re.findall(r'\bv(?:fmadd|fmsub|fnmadd|fnmsub)[a-z0-9]+\b',asm,re.I))
    report['arms'][name]={'compiler':info([cc,'--version']).splitlines()[0],'command':cmd,'accumulator_object':sha(obj),'fused_instruction_count_in_observed_object':fused,'hashes':hashes,'different_from':comparisons,'candidate_count':len(rows),'target_nearest_to_886_57_44_88':target}
    shutil.copy2(raw/'centers.csv',out/(name+'-centers.csv'))
    print(name,'hashed',len(hashes),'vs hosted',len(comparisons['hosted']),'vs scalar',len(comparisons['scalar']),'target',target,flush=True)
    (out/'result.json').write_text(json.dumps(report,indent=2))
print('Complete. This assay scores detector stages on one image tile and has no end-to-end fragmentation score.')
