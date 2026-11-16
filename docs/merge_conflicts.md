# Handling merge conflicts (code, `dvc.lock` and `.dvc` files)

## Team workflow

1. Never commit to `main`. Branch per change: `git switch -c feature/<topic>`.
2. Push and open a pull request; CI (lint, pipeline, tests, security, image build) must pass.
3. Another team member reviews and approves; then merge.
4. Pull `main` often (`git pull --rebase origin main`) so conflicts stay small.

## Ordinary code conflicts

```bash
git switch feature/my-change
git fetch origin && git merge origin/main      # or: git rebase origin/main
# fix the files git lists, remove the <<<<<<< ======= >>>>>>> markers
ruff check src tests && pytest -q
git add <files> && git commit                  # (git rebase --continue when rebasing)
```

The `check-merge-conflict` pre-commit hook refuses commits that still contain conflict markers.

## Conflicts in `dvc.lock`

`dvc.lock` holds the hashes of every pipeline output. Two branches that both ran `dvc repro` with
different data or code will conflict here. **Never hand-merge the hashes**: an edited hash points at a
file that does not exist. Let DVC regenerate the file instead:

```bash
git merge origin/main                 # CONFLICT (content): Merge conflict in dvc.lock
git checkout --theirs dvc.lock        # take either side; the next step overwrites it
dvc pull                              # get the data both sides refer to (where it exists)
dvc repro                             # re-run only the stages whose inputs changed after the merge
git add dvc.lock reports/*.json
git commit -m "Merge main; regenerate dvc.lock"
dvc push                              # upload the new outputs so teammates can pull them
```

Conflicts in metric files (`reports/*.json`) are resolved the same way: they are rewritten by `dvc repro`.

## Conflicts in `.dvc` files

A `.dvc` file is created by `dvc add <file>` (for example a real-scan test set,
`dvc add data/scans_pilot`). It contains one `md5` and a size. If two branches added different
versions of the same data:

```bash
git merge origin/main                 # CONFLICT in data/scans_pilot.dvc
# Option A: keep one version
git checkout --theirs data/scans_pilot.dvc     # or --ours
dvc checkout data/scans_pilot.dvc              # workspace now matches the chosen hash
# Option B: keep both: combine the folders, then re-add
git checkout --ours data/scans_pilot.dvc && dvc checkout data/scans_pilot.dvc
#   copy the other branch's new files in (git show origin/main:data/scans_pilot.dvc -> dvc get / dvc pull)
dvc add data/scans_pilot                       # writes a new md5
git add data/scans_pilot.dvc && git commit
dvc push
```

## Demo to record

```bash
git switch -c demo/conflict-a
#   change configs/pipeline_config.yaml: data.simulation.n_students: 900
dvc repro && git commit -am "A: 900 students" && git switch main
git switch -c demo/conflict-b
#   change the same line to 1100
dvc repro && git commit -am "B: 1100 students"
git merge demo/conflict-a             # conflicts in pipeline_config.yaml and dvc.lock
#   resolve the yaml by hand (pick 1000), then follow the dvc.lock steps above
dvc status                            # up to date
```

Screenshot the conflict and the clean `dvc status` afterwards -> `docs/evidence/merge-conflict-*.png`.
Delete the demo branches afterwards.
