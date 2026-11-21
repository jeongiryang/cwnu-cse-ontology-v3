"""Launch one loopback-only role in the lab's existing vLLM environment."""
from pathlib import Path
import argparse
import json
import os
import socket
import subprocess
import sys
import sysconfig


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("role",choices=["intent","cypher","korean","cypher_comparison"])
    parser.add_argument("--gpu",type=int,required=True)
    parser.add_argument("--port",type=int,required=True)
    parser.add_argument("--memory-gib",type=float,required=True)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--context",type=int,default=8192)
    args=parser.parse_args()
    info=json.loads(Path(__file__).with_name("models.json").read_text())[args.role]
    model_path=args.root/"weights"/info["repo"].split("/")[-1]
    if not (model_path/"config.json").is_file():raise SystemExit("Download the pinned weights into the role directory first.")
    gpu=subprocess.check_output(["nvidia-smi","-i",str(args.gpu),"--query-gpu=uuid,memory.total,memory.free","--format=csv,noheader,nounits"],text=True)
    uuid,total,available=[s.strip() for s in gpu.strip().split(",")]
    requested=args.memory_gib*1024
    if not 0<requested<int(available):raise SystemExit("Requested model allocation exceeds currently free device memory.")
    with socket.socket() as sock:sock.bind(("127.0.0.1",args.port))
    state=args.root/"services"
    state.mkdir(exist_ok=True,parents=True)
    env=os.environ.copy()
    env.update(CUDA_VISIBLE_DEVICES=uuid,HF_HUB_OFFLINE="1",TOKENIZERS_PARALLELISM="false",
               VLLM_NO_USAGE_STATS="1",VLLM_USE_FLASHINFER_SAMPLER="0")
    import torch
    toolkit=Path(sysconfig.get_paths()["purelib"])/"nvidia"/("cu"+torch.version.cuda.split(".")[0])
    bins=[str(Path(sys.executable).parent)]
    if (toolkit/"bin/nvcc").is_file():
        env.update(CUDA_HOME=str(toolkit),CUDA_PATH=str(toolkit),CUDACXX=str(toolkit/"bin/nvcc"))
        bins.append(str(toolkit/"bin"))
    env["PATH"]=os.pathsep.join([*bins,env.get("PATH","")])
    cmd=[sys.executable,"-m","vllm.entrypoints.openai.api_server","--model",str(model_path),"--served-model-name",info["repo"],
         "--host","127.0.0.1","--port",str(args.port),"--dtype","bfloat16","--tensor-parallel-size","1",
         "--max-model-len",str(args.context),"--max-num-seqs","4","--gpu-memory-utilization",f"{requested/int(total):.5f}",
         "--enforce-eager","--language-model-only","--max-num-batched-tokens","2048"]
    with (state/f"{args.role}.log").open("ab",buffering=0) as log:
        child=subprocess.Popen(cmd,env=env,cwd=state,stdin=subprocess.DEVNULL,stdout=log,stderr=log,start_new_session=True)
    record={"role":args.role,"model":info,"pid":child.pid,"logical_port":args.port,"gpu_index":args.gpu,
            "memory_budget_gib":args.memory_gib,"context":args.context}
    (state/f"{args.role}.json").write_text(json.dumps(record,indent=2))
    print(json.dumps(record),flush=True)

if __name__=="__main__":
    main()
