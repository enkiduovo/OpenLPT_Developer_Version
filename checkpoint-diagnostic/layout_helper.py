import json,os,shlex,subprocess
from pathlib import Path
def make_layout(harness,build,module,work):
    cmds=json.loads((build/'compile_commands.json').read_text())
    row=next(r for r in cmds if Path(r['file']).name=='IPR.cpp')
    args=shlex.split(row['command'])
    output=work/'layout-probe'
    del args[args.index('-o'):args.index('-o')+2]
    del args[args.index('-c'):args.index('-c')+2]
    args+=[str(harness/'layout.cpp'),'-o',str(output)]
    subprocess.run(args,cwd=build,check=True)
    layout=json.loads(subprocess.check_output([str(output)],text=True))
    names=subprocess.check_output(['nm','-n','--defined-only',str(module)],text=True)
    ol=[]
    for line in names.splitlines():
        fields=line.split()
        if len(fields)==3 and fields[1] in ('T','t','W') and 'getOTFParam' in fields[2] and '.' not in fields[2]:
            demangled=subprocess.check_output(['c++filt',fields[2]],text=True).strip()
            if demangled.startswith('OTF::getOTFParam('):ol.append((int(fields[0],16),fields[2],demangled))
    assert len(ol)==1,ol
    layout.update(function_value=ol[0][0],symbol=ol[0][1],demangled=ol[0][2])
    output=work/'layout.json';output.write_text(json.dumps(layout,indent=2));return output
