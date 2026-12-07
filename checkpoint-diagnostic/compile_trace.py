"""Add source/variable debug information only to the scientific call path under investigation."""
import os,sys
from pathlib import Path
argv=sys.argv[1:]
trace_files={'myMATH.cpp','OTF.cpp','Shake.cpp','IPR.cpp','STB.cpp','PredField.cpp','Config.cpp','main.cpp','pyOpenLPT.cpp'}
if '-c' in argv and Path(argv[argv.index('-c')+1]).name in trace_files:
    argv.append('-g2')
os.execvp(argv[0],argv)
