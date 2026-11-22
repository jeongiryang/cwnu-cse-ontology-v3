"""Collect a release's first attempts serially using one real browser and serving revision."""
import argparse
from pathlib import Path
import subprocess
import sys
from .teacher import HERE,ROOT


def main():
    p=argparse.ArgumentParser()
    p.add_argument('prefix');p.add_argument('url');p.add_argument('revision');p.add_argument('node')
    p.add_argument('banks',nargs='+');a=p.parse_args()
    academic=ROOT/'evaluation/benchmark630'
    for bank in a.banks:
        if bank=='630':
            questions=academic/'cases.json';manifest=academic/'sheets/cases.json';label=bank
        elif bank=='common':
            questions=ROOT/'evaluation/policy_compare/holdout.json';manifest=academic/'sheets/cases.json';label=bank
        else:
            label,name,fixtures=bank.split(',')
            questions=HERE/(name+'.json');manifest=HERE/'sheets'/(fixtures+'-cases.json')
        subprocess.run([sys.executable,'-X','utf8','-m','evaluation.student_field.measure',a.prefix+'-'+label,str(questions),
                        str(manifest),a.url,a.revision,'--node',a.node],cwd=ROOT,check=True)
    print('Completed',a.prefix,flush=True)


if __name__=='__main__':main()
