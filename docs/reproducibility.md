# Reproducibility: recover an earlier code version and its data

Every pipeline output (raw attempts, features, Feast source tables, both models) is a DVC output in
`dvc.lock`. Git versions `dvc.lock`; DagsHub storage holds the files the hashes point to. A commit
therefore names the code **and** the exact data and models that go with it.

Each MLflow run also logs `git_commit`, `data_version` (the md5 of `attempts_features.parquet` from
`dvc.lock`), `feature_repo_version` and `curriculum_version`, so any run can be traced back to its commit.

## One-time setup

```bash
pip install -r requirements.txt
dvc remote modify dagshub --local access_key_id <DAGSHUB_TOKEN>
dvc remote modify dagshub --local secret_access_key <DAGSHUB_TOKEN>
```

## Demo: go back to the version before hyperparameter tuning and come back

`ec5410c` added Optuna tuning, so the production model today is `xgboost_tuned`. The commit before it,
`8a3fc6b`, promoted plain `xgboost`, with different feature data (md5 `e783e591...`) and a different
model file (md5 `d3672ef8...`).

```bash
# 1. Today: note the data and model versions
git log --oneline -1
dvc status                                   # "Data and pipelines are up to date."
grep -A3 "path: models/production/mastery_model.joblib" dvc.lock | tail -2
python -c "import joblib; m=joblib.load('models/production/mastery_model.joblib'); print(m['name'], m['git_commit'], m['data_version'])"
#   -> xgboost_tuned ...

# 2. Go back: code from git, then the matching data and models from DVC
git switch --detach 8a3fc6b
dvc pull                                     # downloads that commit's outputs from DagsHub
dvc checkout                                 # puts them in the workspace
dvc status                                   # up to date: data and code match again
grep -A3 "path: models/production/mastery_model.joblib" dvc.lock | tail -2     # md5 d3672ef8...
python -c "import joblib; m=joblib.load('models/production/mastery_model.joblib'); print(m['name'], m['git_commit'], m['data_version'])"
#   -> xgboost ...  (data_version e783e591...)

# 3. Prove it reproduces: re-running the pipeline changes nothing
dvc repro                                    # "Stage ... didn't change, skipping"

# 4. Back to the latest version
git switch main
dvc checkout
```

If `dvc pull` at an old commit says a file is missing from the remote, that version was never pushed.
In that case `dvc repro` rebuilds it from the code and parameters of that commit, because the
simulator is seeded (`data.simulation.seed`) and `.gitattributes` fixes line endings, so the hashes
come out the same on Windows, macOS and Linux.

## Find the commit behind any MLflow run or model

```bash
# From a run in the MLflow UI: Parameters -> git_commit, data_version
git show <git_commit> --stat
git show <git_commit>:dvc.lock | grep -A2 attempts_features.parquet   # same md5 as data_version

# From the running API
curl localhost:5000/model-info        # mastery_model.git_commit, data_version, curriculum_version
```

## Evidence to capture

- Terminal output of steps 1 to 4 (screenshot or `script` log) -> `docs/evidence/reproducibility.png`
- DagsHub repo, "Data" tab, showing the DVC-tracked files
- An MLflow run's parameters showing `git_commit` and `data_version`
