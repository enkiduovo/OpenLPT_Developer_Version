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
cmds=json.loads((build/'compile_commands.json').read_text());cm=build/'CMakeFiles/OpenLPT.dir/link.txt';link=shlex.split(cm.read_text());libs=link[link.index('-o')+2:]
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
def compile(src,base):
    pick=next(z for z in cmds if Path(z['file']).name==base);cmd=shlex.split(pick['command']);obj=work/(src.name+'.o');cmd[cmd.index('-o')+1]=str(obj);cmd[cmd.index('-c')+1]=str(src);run(cmd,Path(pick['directory']));return obj,cmd
objects=[];used=[]
for src,base in [(work/'stage_main.cpp','main.cpp'),(work/'CircleIdentifier.cpp','CircleIdentifier.cpp'),(work/'chaccum.cpp','chaccum.cpp')]:
    obj,cmd=compile(src,base);objects.append(str(obj));used.append(cmd)
exe=work/'detector-stages';run([link[0],'-fopenmp',*objects,'-o',str(exe),*libs],build);lst=work/'image-list.txt';lst.write_text(str(image)+'\n');run([str(exe),str(lst),str(out/'centers.csv'),str(out/'00-decoded-roi.f64')]);
def info(argv):return subprocess.run(argv,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,check=False).stdout
facts={'input':image.name,'input_sha256':hashlib.sha256(image.read_bytes()).hexdigest(),'compiler_and_flags':used,'host':platform.uname()._asdict(),'lscpu':info(['lscpu']),'ldd':info(['ldd',str(exe)]),'glibc':info(['ldd','--version']),'compiler':info([link[0],'--version']),'openmp_environment':{k:v for k,v in os.environ.items() if k.startswith(('OMP_','GOMP_','GLIBC_'))},'sources':{k:hashlib.sha256(v.read_bytes()).hexdigest() for k,v in paths.items()},'stage_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(out.iterdir()) if p.is_file() and p.suffix!='.json'}}
(out/'metadata.json').write_text(json.dumps(facts,indent=2));print('stages',len(facts['stage_sha256']),'image',facts['input_sha256'],flush=True)
