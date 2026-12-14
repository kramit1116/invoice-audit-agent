# Full local-model evaluation on Kaggle

Status: **written, not run on a GPU.** The only part checked is `--smoke` (see the end), on a CPU.
The model download names, the CUDA build of `llama-cpp-python` and the server flags are untested
here. Expect to fix small things on the first run.

Steps (the lead runs these; they need the Kaggle CLI and a Kaggle account):

1. Make the dataset that holds the code:

   ```
   mkdir -p /tmp/ds && git archive --format=tar.gz -o /tmp/ds/repo.tar.gz claude/build-finish
   cp eval/kaggle/dataset-metadata.json /tmp/ds/
   kaggle datasets create -p /tmp/ds        # private by default
   ```

2. Replace `REPLACE_WITH_KAGGLE_USERNAME` in `kernel-metadata.json`, then push the private notebook
   (GPU and internet are switched on in that file):

   ```
   kaggle kernels push -p eval/kaggle
   kaggle kernels output <username>/invoice-audit-local-eval -p results-from-kaggle
   ```

3. Check the JSON files, copy them into `results/`, and only then quote them in the README. The files
   record the date, GPU name and commit because the eval command writes those itself.

What the script does: unpack the archive, install the package and Tesseract, build
`llama-cpp-python` with CUDA, download the GGUF model, start its server, run
`invoice-audit eval` for the `local` and `cascade` readers on the dev and test splits, and write
`/kaggle/working/results/*.json`.

Model: `Qwen3.5-2B-Q4_K_M` from `unsloth/Qwen3.5-2B-GGUF` (change with `MODEL_REPO`, `MODEL_FILE`,
`LOCAL_MODEL`). These names came from the earlier local run's notes, not from a fresh check.

CPU check without a model (set `KAGGLE_WORKING` to a scratch folder): `python eval/kaggle/run_eval.py --smoke --repo .` generates the dev set and
evaluates 5 invoices with the rules reader.
