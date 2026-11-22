"""Serve an immutable checkout with the same measurable runner admission as the live app."""
import argparse
from contextlib import asynccontextmanager
import importlib.util
from pathlib import Path
import os
import subprocess
import sys

import uvicorn


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("checkout", type=Path)
    parser.add_argument("port", type=int)
    args = parser.parse_args()
    root = args.checkout.resolve()
    product = subprocess.check_output(["git","rev-parse","HEAD"], cwd=root,text=True).strip()
    if subprocess.run(["git","diff","--quiet","HEAD","--","curriculum","data","web","evaluation/rc12_app.py"],cwd=root).returncode:
        raise RuntimeError("Product worktree has uncommitted changes")
    os.environ["V3_BUILD_ID"] = product
    sys.path.insert(0,str(root))
    from curriculum import web
    from curriculum.models import RC12_TAG
    from evaluation.rc12_app import app

    # Older checkouts have no request-scoped queue timing. Only instrument transport admission.
    if not hasattr(web,"observed_answer"):
        source = Path(__file__).resolve().parents[2]/"curriculum/model_queue.py"
        spec = importlib.util.spec_from_file_location("frozen_model_queue",source)
        queue = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(queue)
        original_lifespan = app.router.lifespan_context
        original_answer = web.answer

        @asynccontextmanager
        async def admitted(app):
            async with original_lifespan(app):
                original = app.state.models
                app.state.models = queue.ModelSlots(original,RC12_TAG)
                try:
                    yield
                finally:
                    app.state.models = original
        app.router.lifespan_context = admitted
        web.answer = lambda *args: queue.observed_answer(original_answer,*args)
    uvicorn.run(app,host="127.0.0.1",port=args.port,log_level="warning",access_log=False)


if __name__=="__main__":
    main()
