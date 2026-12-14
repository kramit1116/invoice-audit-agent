# Evaluation on a Kaggle GPU

Runs every reader that needs no paid API (perfect, rules, local model, cascade) on the dev and test
splits, and the local model on the prompt-injection split. One T4 is used.

1. Pack the repository with its history, so that each result file can name the commit:

   ```
   mkdir -p /tmp/ds && git bundle create /tmp/ds/repo.bundle HEAD
   cp eval/kaggle/dataset-metadata.json /tmp/ds/
   ```

2. Replace `REPLACE_WITH_KAGGLE_USERNAME` in both metadata files (in a copy; do not commit it), then:

   ```
   kaggle datasets create -p /tmp/ds        # private by default
   kaggle kernels push -p eval/kaggle
   kaggle kernels output <username>/invoice-audit-local-eval -p results-from-kaggle
   ```

3. Check the JSON files, copy them into `results/`, and only then quote them in the README.

The script builds llama.cpp at the tag the local model reader was developed against, and downloads
`Qwen3.5-2B-Q4_K_M.gguf` at a fixed revision. An earlier version of this script used the server from
`llama-cpp-python`; it was replaced before its first run because it is a different server from the one
the reader was tested with.

CPU check without a model: `KAGGLE_WORKING=/tmp/k python eval/kaggle/run_eval.py --smoke --repo .`
