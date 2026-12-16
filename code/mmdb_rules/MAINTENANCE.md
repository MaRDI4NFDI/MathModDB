# Maintenance protocol: keeping MathModDB's rules and data in good shape

This protocol describes the regular maintenance of MathModDB's validation rules. It has two goals:

- **keep the rules up to date** as MathModDB grows and its modelling changes;
- **find and fix errors in the data** on the MaRDI portal.

## Quick start: one maintenance round

The short version of the cycle in section 4, for a round in this repository. Run the commands in PowerShell. `<date>` stands for the date of the round, e.g. `2026-12`.

**0. Setup (once per round)**

```powershell
cd <path to your clone>\MathModDB
git switch main
git pull
git switch -c cycle-<date>
cd code\mmdb_rules
New-Item -ItemType Directory -Force -Path academic_discipline, research_problem, mathematical_model, formula, computational_task, quantity, quantity_kind
```

The branch keeps `main` unchanged until the round is finished. The class folders are not in git and must exist before the first logged command.

**1. Data quality: find and fix errors**

```powershell
py -X utf8 -u mmdb_rules.py validate --xlsx "violations\violations_$(Get-Date -Format yyyy-MM-dd_HHmm).csv" 2>&1 | Tee-Object -FilePath "validate_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
```

Go through the violation file in `violations\`. The CSV files are committed unchanged as the record of each round, so don't edit or save them in Excel (German Excel saves CSV with semicolons and another encoding). For triage, open the CSV and save a copy as `.xlsx` (not committed), or write what you did (fixed on the portal, rule too strict, unclear) in `violations\notes.md` or the pull request. Fix wrong items on the portal. Where an item is correct and the rule is too strict, note it for step 2. After a few minutes (the query service lags behind the portal), run `validate` again: fixed rows disappear.

**2. Mine new rules and decide**

```powershell
py -X utf8 -u mmdb_rules.py prepare 2>&1 | Tee-Object -FilePath "prepare_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
```

Open each `<class>\review.xlsx`. New proposals come first, earlier decisions are filled in. Decide approve / reject / defer (section 5), save, close Excel.

```powershell
py -X utf8 -u mmdb_rules.py apply --reviewer "<your name>" 2>&1 | Tee-Object -FilePath "apply_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
```

**3. Check the data with the new rules**

`apply` writes the violations under the new rules to `<class>\after.xlsx`. Fix them on the portal, then run `validate` from step 1 once more.

**4. Save**

```powershell
py mmdb_rules.py archive "cycle-<date>" --note "what was fixed and decided"
git add .
git status
git commit -m "Rules cycle <date>"
git push -u origin cycle-<date>
```

`git status` should list only `rules.json`, `candidates.json`, `queries/`, `MathModDB_validate_generated.py` and the new CSV files in `violations/`; other Excel files, logs and `runs/` are ignored. Open a pull request on GitHub. After it is merged, tag the new rules version on `main`:

```powershell
git switch main
git pull
git tag -a rules-<yyyy-mm-dd> -m "rules.json after cycle <date>"
git push origin rules-<yyyy-mm-dd>
```

Tag only after the merge, otherwise the tag points to a version without the new rules.

## 1. Ground rules

1. **One folder.** Run every command from this folder. Class subfolders only hold Excel files and logs.
2. **`rules.json` is the single source of truth.** Change it only through `apply` (decisions in `review.xlsx`) or `add-rule`. Never edit `rules.initial.json`, and never delete `candidates.json`: it holds every decision ever made.
3. **Rules and data change one at a time.** In one cycle, first fix the data with the current rules, then review new proposals. Then you always know whether a change in violations comes from the data or from the rules.
4. **Close Excel** before running a command that reads or writes a file.
5. **Archive at the end of every cycle** (`archive`) and **commit** `rules.json` and `candidates.json`. Git holds the history of the rules; the archives in `runs\` (not committed) keep the Excel files and logs of each cycle.
6. **Log every command** with `Tee-Object`, as in the examples below.

## 2. Roles

| Role | Does | Typically |
|---|---|---|
| **Curator** | decides on proposals, changes rules, runs the commands | one person (e.g. Aurela) |
| **Editors** | fix items on the portal from the violation list | the curator and/or colleagues |

One curator is enough. A second person is only needed if you want to check how consistent the decisions are (`agreement`, see section 7).

## 3. When to run a cycle

| Occasion | What to run |
|---|---|
| **Regularly**, e.g. once a month | full cycle (section 4) |
| **After a bulk import or larger editing session** | full cycle for the affected classes |
| **Quick health check**, any time | step A only (validation) |
| **A known modelling decision** (e.g. "every formula needs a source") | `add-rule` (section 6), then step A |

## 4. The cycle

### A. Validate: where are the errors?

```powershell
py -X utf8 -u mmdb_rules.py validate --xlsx "violations\violations_$(Get-Date -Format yyyy-MM-dd_HHmm).csv" 2>&1 | Tee-Object -FilePath "validate_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
```

This runs all active rules against the live portal and writes one row per violation: item, value, rule, explanation. For one class, add `--class formula`.

Check the log first. If it shows `ERROR` or "Completed with errors", a class is missing from the file: run it again, if necessary with `--class`.

### B. Triage: data wrong or rule wrong?

Go through the violation file and decide for each row (add a column `action` in Excel):

| The item is … | Action |
|---|---|
| really wrong | **fix the data** (step C) |
| correct, the rule is too strict | **fix the rule** (step E): reject the rule or edit its values in `review.xlsx` |
| linked to a merged or deleted item | **fix the data**: point the statement to the current item, or remove it |
| unclear | leave it, note why, and discuss it |

Typical errors seen so far:
- values of the wrong class (*has part(s)*, *subclass of*);
- links to merged items (redirects) or deleted items;
- *defining formula* without *in defining formula*;
- a missing or duplicate MaRDI profile type.

### C. Fix the data on the portal

Edit the items, and keep a short fix log in `notes.md` or in the violation file: item, what was changed, date. The query service can lag a few minutes behind the portal, so wait a little before step D.

### D. Validate again: did the fixes work?

Run step A again with today's date. Fixed violations disappear. Anything still there was either not fixed or the fix didn't take; anything new points to a fix that broke something else.

### E. Mine and review: are new rules needed?

Do this in every regular cycle, and always after new kinds of content were added (new properties, new roles, new classes of values).

```powershell
py -X utf8 -u mmdb_rules.py prepare 2>&1 | Tee-Object -FilePath "prepare_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
```

For a single class, add `--class quantity`, and log into the class folder instead.

Each `<class>\review.xlsx` lists the new proposals first, then all earlier decisions, already filled in. Decide on the new ones (section 5), save, close, then:

```powershell
py -X utf8 -u mmdb_rules.py apply --reviewer "<your name>" 2>&1 | Tee-Object -FilePath "apply_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
```

`apply` creates, extends or switches off rules, regenerates the queries and `MathModDB_validate_generated.py`, and writes `after.xlsx` and `report.xlsx`. Rejecting a proposal never hides wrong data: if a rejected pattern stems from wrong statements, they stay violations of the existing rules and show up in the next validation (step A).

### F. Archive

```powershell
py mmdb_rules.py archive "cycle-$(Get-Date -Format yyyy-MM)" --note "what was fixed and decided"
```

## 5. How to decide on a proposal

| decision | when |
|---|---|
| approve | the pattern is how MathModDB is meant to be modelled |
| reject | the pattern should not be enforced: not worth a rule, or it only exists because data is wrong (fix the data) |
| defer | can't decide yet: resolve in the next cycle |

Leave the `reason` column empty; only the decision is used.

- Write a short **note** for anything that isn't obvious.
- Edit **values** only to approve a rule with fewer or different values than proposed.
- Rows marked **`[rare]`** were seen fewer than 3 times. They are often data errors: reject them, and their statements remain violations.
- **Changing your mind** works in the same file: change the decision and run `apply` again. An approved rule that you now reject is switched off, and its added values are removed.
- **Changing only the note**: run `apply --no-validate`. The reviewer and date of the original decision stay as they were.

## 6. Adding and changing rules directly

For requirements you already know, no mining is needed:

```powershell
py mmdb_rules.py add-rule required --class formula --property P286                      # every formula needs a source
py mmdb_rules.py add-rule required --class quantity --property P1460 --value Q6534271    # profile type with this value
py mmdb_rules.py add-rule max      --class formula --property P989 --max 1               # at most one defining formula
py mmdb_rules.py add-rule requires --class quantity --property P989 --then P983          # defining formula -> in defining formula
```

Then run `apply` (or `build` and `validate`). Rules added this way are marked `manual`.

To switch a rule off without deleting it, set `"enabled": false` for it in `rules.json` and run `build`. Make such edits in a text editor, one at a time, and archive afterwards.

**Settings.** The mining thresholds are in `rules.json` → `settings.mining`. Raise `structure_min_items` or `structure_min_share` if a class produces too many structural proposals, and lower them if you miss patterns. Properties that should never be proposed go into `exclude_properties`.

## 7. Optional tools

| Command | Use |
|---|---|
| `py mmdb_rules.py report` | overview per class: proposals, decisions, rules, coverage, violations |
| `py mmdb_rules.py status` | short summary of rules and proposals |
| `py mmdb_rules.py sample --n 20 --force` | random sample of violations to judge, to check that the rules are not too strict |
| `py mmdb_rules.py prepare --second-copy` and `py mmdb_rules.py agreement` | a second person reviews independently; agreement and Cohen's kappa |

**Sharing the validation.** `MathModDB_validate_generated.py` contains all current rules and needs nothing but Python. Colleagues can run `py MathModDB_validate_generated.py --xlsx violations.xlsx` without this folder.

## 8. Quick reference

| Goal | Command |
|---|---|
| find errors | `validate --xlsx violations\violations_<date>_<time>.csv` |
| look for new rules | `prepare`, decide in `review.xlsx`, `apply` |
| add a known rule | `add-rule required/max/requires …`, then `apply` |
| change a decision | edit `review.xlsx`, `apply` |
| freeze the state | `archive <label>` |

## 9. If something goes wrong

| Message | What to do |
|---|---|
| *Cannot write … is it open in Excel?* | close the file and run the command again |
| *… has N decision(s) that were not applied yet* | run `apply` first, then `prepare` |
| *timeout -- retrying with batches of …* | nothing: the batch size is reduced automatically; if it keeps failing, add `--batch 25 --timeout 120` |
| *unknown candidate id* | the review file comes from another folder; always work in this folder |
| a class is missing in the violation file | the query failed; run `validate --class <class>` again |
| something went badly wrong | copy the last good state from `runs\` back into this folder |
