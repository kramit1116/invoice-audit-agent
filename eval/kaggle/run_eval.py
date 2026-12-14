"""Full evaluation on a Kaggle GPU notebook.

Clones the repository from a git bundle in an attached dataset (see README.md), builds the llama.cpp
server this project is written for, runs `invoice-audit eval` for every reader that needs no paid
API, and writes the result files to /kaggle/working/results.

Nothing here invents numbers: the result files are written by the repository's own eval command. A
run that fails is reported at the end and leaves no file behind.
Use --smoke to check the plumbing on a CPU with no model (rules reader, 5 invoices).
"""

import argparse
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

WORK = Path(os.environ.get("KAGGLE_WORKING", "/kaggle/working"))
INPUT = Path(os.environ.get("KAGGLE_INPUT", "/kaggle/input"))
BUILD = Path(os.environ.get("BUILD_DIR", "/tmp/build"))  # noqa: S108  (outside the saved output)
LLAMA_CPP = "b13171"
MODEL_URL = (
    "https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/"
    "f6d5376be1edb4d416d56da11e5397a961aca8ae/Qwen3.5-2B-Q4_K_M.gguf"
)
MODEL_NAME = "Qwen3.5-2B-Q4_K_M"
PORT = 8091
RUNS = [
    (reader, split)
    for reader in ("perfect", "rules", "local", "cascade")
    for split in ("dev", "test")
] + [("local", "attack")]


def run(*cmd: str, cwd: Path | None = None, env: dict[str, str] | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True, env={**os.environ, **(env or {})})  # noqa: S603


def clone() -> Path:
    found = sorted(INPUT.glob("**/repo.bundle"))
    if not found:
        sys.exit(f"no repo.bundle under {INPUT}: attach the dataset described in README.md")
    target = BUILD / "repo"
    run("git", "clone", "-q", str(found[0]), str(target))
    return target


def build_server() -> Path:
    source = BUILD / "llama.cpp"
    run("git", "clone", "-q", "--depth", "1", "--branch", LLAMA_CPP,
        "https://github.com/ggml-org/llama.cpp", str(source))  # fmt: skip
    # Kaggle mounts the driver library outside the folders CMake searches.
    places = ("/usr/local/nvidia/lib64", "/usr/lib/x86_64-linux-gnu", "/usr/local/cuda/lib64/stubs")
    driver = next(path for place in places for path in sorted(Path(place).glob("libcuda.so*")))
    # 75 is the architecture of the T4. Building for one card keeps this to minutes.
    run("cmake", "-S", str(source), "-B", str(source / "build"), "-DCMAKE_BUILD_TYPE=Release",
        "-DGGML_CUDA=ON", "-DCMAKE_CUDA_ARCHITECTURES=75", "-DLLAMA_BUILD_TESTS=OFF",
        f"-DCUDA_cuda_driver_LIBRARY={driver}")  # fmt: skip
    run("cmake", "--build", str(source / "build"), "--target", "llama-server", "-j", "4")
    return source / "build" / "bin" / "llama-server"


def start_server(binary: Path) -> subprocess.Popen[bytes]:
    model = BUILD / "model.gguf"
    run("curl", "-sSfL", "--retry", "5", "-o", str(model), MODEL_URL)
    log = (WORK / "llama-server.log").open("wb")
    server = subprocess.Popen(  # noqa: S603
        [str(binary), "-m", str(model), "--host", "127.0.0.1", "--port", str(PORT),
         "-ngl", "99", "-c", "8192", "--parallel", "1", "--jinja",
         "--reasoning-budget", "0"],
        stdout=log, stderr=log, env={**os.environ, "CUDA_VISIBLE_DEVICES": "0"},
    )  # fmt: skip
    for _ in range(150):
        if server.poll() is not None:
            break
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2)
            return server
        except OSError:
            time.sleep(2)
    server.kill()
    print((WORK / "llama-server.log").read_text(errors="replace")[-3000:])
    sys.exit("the model server did not start")


def gpu_name() -> str:
    command = ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"]
    done = subprocess.run(command, capture_output=True, text=True, check=True)  # noqa: S603
    return done.stdout.strip().splitlines()[0]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true", help="CPU check: rules reader, 5 invoices")
    parser.add_argument("--repo", type=Path, help="use this checkout instead of the dataset")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()

    BUILD.mkdir(parents=True, exist_ok=True)
    backend = (args.repo.resolve() if args.repo else clone()) / "backend"
    data, results = BUILD / "data", WORK / "results"
    cli = ["uv", "run", "--no-sync", "invoice-audit"]
    if shutil.which("uv") is None:
        run(sys.executable, "-m", "pip", "install", "-q", "uv")
    run("uv", "sync", "--locked", "--no-dev", cwd=backend)
    if args.smoke:
        run(*cli, "data", "--split", "dev", "--out", str(data), cwd=backend)
        run(*cli, "eval", "--reader", "rules", "--split", "dev", "--limit", "5",
            "--data", str(data), "--out", str(results), cwd=backend)  # fmt: skip
        return 0

    run("apt-get", "update", "-qq")
    run("apt-get", "install", "-y", "-qq", "tesseract-ocr")
    run(*cli, "data", "--out", str(data), cwd=backend)
    env = {
        "LOCAL_MODEL": MODEL_NAME,
        "LOCAL_MODEL_URL": f"http://127.0.0.1:{PORT}",
        "LOCAL_MODEL_HARDWARE": f"{gpu_name()}, llama.cpp {LLAMA_CPP} CUDA",
    }
    limit = ["--limit", str(args.limit)] if args.limit else []
    server, failed = start_server(build_server()), []
    try:
        for reader, split in RUNS:
            try:
                run(*cli, "eval", "--reader", reader, "--split", split, "--data", str(data),
                    "--out", str(results), *limit, cwd=backend, env=env)  # fmt: skip
            except subprocess.CalledProcessError:
                failed.append(f"{split}-{reader}")
    finally:
        server.terminate()
    if (data / "recordings").exists():
        shutil.copytree(data / "recordings", WORK / "recordings", dirs_exist_ok=True)
    print("results:", sorted(p.name for p in results.glob("*.json")))
    print("failed:", failed or "none")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
