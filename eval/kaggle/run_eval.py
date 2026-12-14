"""Full local-model evaluation on a Kaggle GPU notebook.

Reads the repository from an attached dataset (a tar.gz made by `git archive`, see README.md),
starts a llama.cpp-compatible server on the GPU, runs `invoice-audit eval` for the model readers,
and writes the result files to /kaggle/working/results.

Nothing here invents numbers: the result files are written by the repository's own eval command.
Use --smoke to check the plumbing on a CPU with no model (rules reader, 5 invoices).
"""

import argparse
import json
import os
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

WORK = Path(os.environ.get("KAGGLE_WORKING", "/kaggle/working"))
INPUT = Path(os.environ.get("KAGGLE_INPUT", "/kaggle/input"))
# Model file in Hugging Face repo form. Check that the names exist before the first run.
MODEL_REPO = os.environ.get("MODEL_REPO", "unsloth/Qwen3.5-2B-GGUF")
MODEL_FILE = os.environ.get("MODEL_FILE", "Qwen3.5-2B-Q4_K_M.gguf")
MODEL_NAME = os.environ.get("LOCAL_MODEL", "Qwen3.5-2B-Q4_K_M")
PORT = 8091


def run(*cmd: str, cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True, env={**os.environ, **(env or {})})  # noqa: S603


def find_archive() -> Path:
    found = sorted(INPUT.glob("**/repo*.tar.gz"))
    if not found:
        sys.exit(f"no repo*.tar.gz under {INPUT}: attach the dataset described in eval/kaggle/README.md")
    return found[0]


def unpack(archive: Path) -> Path:
    target = WORK / "repo"
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as tar:
        tar.extractall(target, filter="data")
    return target


def install(repo: Path) -> None:
    run("apt-get", "install", "-y", "-qq", "tesseract-ocr")
    run(sys.executable, "-m", "pip", "install", "-q", str(repo / "backend"))


def start_server(gpu_layers: int) -> subprocess.Popen[bytes]:
    from huggingface_hub import hf_hub_download  # installed with the server below

    model = hf_hub_download(MODEL_REPO, MODEL_FILE)
    server = subprocess.Popen(  # noqa: S603
        [sys.executable, "-m", "llama_cpp.server", "--model", model, "--port", str(PORT),
         "--n_gpu_layers", str(gpu_layers), "--n_ctx", "8192", "--model_alias", MODEL_NAME],
    )  # fmt: skip
    for _ in range(120):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/v1/models", timeout=2)  # noqa: S310
            return server
        except OSError:
            time.sleep(2)
    server.kill()
    sys.exit("the model server did not start")


def gpu_name() -> str:
    try:
        out = subprocess.run(  # noqa: S603
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],  # noqa: S607
            capture_output=True, text=True, check=True,
        )  # fmt: skip
        return out.stdout.strip().splitlines()[0]
    except (OSError, subprocess.CalledProcessError):
        return "no GPU found"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true", help="CPU check: rules reader, 5 invoices")
    parser.add_argument("--repo", type=Path, help="use this checkout instead of the dataset")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    repo = args.repo or unpack(find_archive())
    if not args.smoke:
        install(repo)
        run(sys.executable, "-m", "pip", "install", "-q", "llama-cpp-python[server]", "huggingface_hub",
            env={"CMAKE_ARGS": "-DGGML_CUDA=on"})  # fmt: skip
    data, results = WORK / "data", WORK / "results"
    cli = [sys.executable, "-m", "invoice_audit.cli"]
    env = {"INVOICE_AUDIT_ROOT": str(repo)}
    run(*cli, "data", "--out", str(data), *(["--split", "dev"] if args.smoke else []), env=env)
    if args.smoke:
        run(*cli, "eval", "--reader", "rules", "--split", "dev", "--limit", "5",
            "--data", str(data), "--out", str(results), env=env)  # fmt: skip
        return
    hardware = gpu_name()
    server = start_server(gpu_layers=99)
    try:
        for reader in ("local", "cascade"):
            for split in ("dev", "test"):
                extra = ["--limit", str(args.limit)] if args.limit else []
                run(*cli, "eval", "--reader", reader, "--split", split, "--data", str(data),
                    "--out", str(results), *extra,
                    env={**env, "LOCAL_MODEL": MODEL_NAME, "LOCAL_MODEL_URL": f"http://127.0.0.1:{PORT}",
                         "LOCAL_MODEL_HARDWARE": hardware})  # fmt: skip
    finally:
        server.terminate()
    print(json.dumps(sorted(p.name for p in results.glob("*.json"))))


if __name__ == "__main__":
    main()
