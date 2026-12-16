# Evaluation protocol: expert-curated validation rules for MathModDB

> **Historical record.** This protocol produced the results of the TGDK paper (rounds of 13–23 November 2026, final run 2026-11-23). It was written for a single working folder without a repository; in this repository the tool lives in `code/mmdb_rules/`. The run archives (`runs/`) are not part of the repository. For ongoing work use `MAINTENANCE.md`.

This protocol produces the results for the TGDK paper. Everything lives in one folder on your drive: two input files, everything else generated. A frozen copy of each milestone is kept in `runs/`. No repository is needed.

## 1. What we measure

| # | Question | Where the number comes from |
|---|---|---|
| Q1 | How large is MathModDB, and how long does mining take? | `report.xlsx` → *classes* (items, statements, properties used); the prepare logs (time) |
| Q2 | What does mining propose? | `report.xlsx` → *proposals* (per class and proposal type) |
| Q3 | How precise is mining? | *approval rate %* (approved ÷ decided), per class and type |
| Q4 | Does mining reveal errors in the data? | *DATA-ERROR* counts, `report.xlsx` → *data errors* |
| Q5 | How much more of the data is checked? | *coverage* with the initial rules vs. now (share of statements and of properties) |
| Q6 | What do the rules find? | violations with the initial rules, before and after |
| Q7 | How precise is the validation? | *precision %* from a hand-judged sample of violations |
| Q8 | How effective is fixing the data? | violations after round 1 vs. before round 2 |
| (Q9) | Optional: how reliable are the decisions? | `agreement.xlsx` (Cohen's κ), only with a second reviewer |

One reviewer is enough for Q1–Q8.

## 2. Ground rules

1. **One folder, generated from two files.** Start with only `MathModDB_validate.py` and `mmdb_rules.py`. Run every command from this folder.
2. **Don't edit the portal during round 1.** Collect data errors and fix them only in step 6. Otherwise rule effects and data fixes cannot be separated.
3. **Archive after every milestone** (`archive`). Each archive is a dated copy of all files in `runs/`, with a `RUN_INFO.txt` (date, file fingerprints, counts).
4. **Write down the run dates.** The portal is live. The archive folders record the dates automatically.
5. **Close Excel before running a command** that reads or writes the file.

## 3. How to decide on a proposal

Each row in `review.xlsx` is one proposal. Fill in three columns:

| decision | reason | when |
|---|---|---|
| approve | `INTENDED` | the pattern is correct modelling and should be enforced |
| reject | `DATA-ERROR` | the pattern exists only because data is wrong. It goes to the fix list |
| reject | `IRRELEVANT` | true, but not worth a rule |
| defer | `UNSURE` | cannot be decided now. Resolve before the final round |

- **note:** one short sentence on why. These sentences are quotable examples for the paper.
- **values:** edit only when you approve a rule with fewer or different values than proposed.
- Rows marked `[rare]` occurred fewer than 3 times. Decide on them like the others.

## 4. Round 1

All commands are for PowerShell. Every command writes a log with date and time.

**Step 1: set up (once).**

```powershell
py mmdb_rules.py init --from MathModDB_validate.py
New-Item -ItemType Directory -Force -Path academic_discipline, research_problem, mathematical_model, formula, computational_task, quantity, quantity_kind
```

`init` must report 57 rules.

**Step 2: mine all classes.**

```powershell
py -X utf8 -u mmdb_rules.py prepare 2>&1 | Tee-Object -FilePath "round1_prepare_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
py mmdb_rules.py archive round1-prepared
```

With a second reviewer, add `--second-copy` to `prepare` (see section 5).

This produces, for each class:
- `review.xlsx`, the proposals;
- `initial.xlsx`, the violations with the original rules (the baseline);
- `before.xlsx`, the same as `initial.xlsx` in round 1.

**Step 3: decide.** Work through each `<class>\review.xlsx` as described in section 3, then save and close.

**Step 4: apply.**

```powershell
py -X utf8 -u mmdb_rules.py apply --reviewer "<your name>" 2>&1 | Tee-Object -FilePath "round1_apply_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
py mmdb_rules.py archive round1-applied
```

This produces `after.xlsx` per class and `report.xlsx` with four sheets: classes, proposals, rules and data errors.

To correct a decision later, change it in `review.xlsx` and run `apply` again. A rejected rule that was approved before is switched off, and an approved one is created or switched back on.

**Step 5: precision of the validation.**

```powershell
py mmdb_rules.py sample --n 20
```

Each `<class>\precision.xlsx` holds a random sample of at most 20 violations from `after.xlsx`. The fixed seed makes the sample reproducible. Judge every row in the `judgement` column:
- `real-error`: the item really is wrong;
- `false-alarm`: the item is fine and the rule is too strict;
- `unsure`.

Then run:

```powershell
py mmdb_rules.py report
py mmdb_rules.py archive round1-precision
```

A false alarm usually means a rule needs fixing. Change the decision or values in `review.xlsx` and run `apply` again **before** round 2. Write down which rules you changed this way.

## 5. Optional: a second reviewer

Run step 2 with `--second-copy`. Each class folder then also contains an empty `review_second.xlsx`. The second person fills it in **without looking at `review.xlsx`**. After both are done:

```powershell
py mmdb_rules.py agreement
```

`agreement.xlsx` gives the agreement in % and Cohen's κ, in total, per class and per proposal type. A second sheet lists the disagreements. Settle them together, write the final decisions into `review.xlsx`, and continue with step 4.

For the paper, κ above 0.6 is usually read as substantial agreement, and above 0.8 as almost perfect.

## 6. Fix the data

`report.xlsx` → *data errors* lists every proposal with reason `DATA-ERROR`, with links to the affected items.

1. Fix the items in the portal.
2. Mark `yes` in the `fixed` column, and note the date of the fixes.
3. Archive the report: `py mmdb_rules.py archive data-fixed`

## 7. Round 2

```powershell
py -X utf8 -u mmdb_rules.py prepare 2>&1 | Tee-Object -FilePath "round2_prepare_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
py mmdb_rules.py archive round2-prepared
```

- **`before.xlsx`** now shows the effect of the data fixes, with the round 1 rules on corrected data (Q8).
- **`review.xlsx`** keeps your round 1 decisions filled in. New rows are mostly the rare values that are now proposed one by one. Decide on them, and on everything still deferred.

```powershell
py -X utf8 -u mmdb_rules.py apply --reviewer "<your name>" 2>&1 | Tee-Object -FilePath "round2_apply_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
py mmdb_rules.py archive final
```

The archive `runs/<date>_final` holds the numbers for the paper. From here on, only write.

## 8. From files to paper

| Paper element | Source in `runs/<date>_final` |
|---|---|
| Dataset table (items, statements, properties per class) | `report.xlsx` → classes |
| Mining results: proposals per type and class, approval rate | `report.xlsx` → proposals |
| Data errors found by mining, with examples | `report.xlsx` → data errors; notes in `candidates.json` |
| Rules: 57 initial → + mined + manual, by kind | `report.xlsx` → rules |
| Coverage before/after mining | `report.xlsx` → classes |
| Violations: initial rules, round 1 after, round 2 before/after | `report.xlsx` → classes, plus the round 1 archive |
| Precision of the validation | `report.xlsx` → classes; `<class>\precision.xlsx` |
| Effect of data fixes | round 1 *after* vs. round 2 *before* |
| (Agreement κ) | `agreement.xlsx` |
| Running example | follow *Plate with a hole* (Q6775296) through review, rules and violations |

Supplementary material for Zenodo: the final `runs/` folder as a zip. It contains the tool, the original script, the initial and final rules, every decision with reviewer, date and reason, logs, the reports, and the generated SPARQL queries.

## 9. Timeline (deadline 14 December)

| By | Milestone |
|---|---|
| 18 Nov | Round 1 mined (step 2) |
| 24 Nov | Round 1 decided and applied (steps 3–4); optional second review done |
| 27 Nov | Precision sample judged (step 5) |
| 29 Nov | Data fixed (step 6) |
| 2 Dec | Round 2 done, `final` archived. Numbers frozen |
| 2–14 Dec | Writing |

## 10. If something goes wrong

| Message | What to do |
|---|---|
| *Cannot write … is it open in Excel?* | Close the file and run the command again |
| *… has N decision(s) that were not applied yet* | Run `apply` first, then `prepare` |
| *timeout -- retrying with batches of …* | Nothing to do: the batch size is reduced automatically. If it keeps failing, add `--batch 25 --timeout 120` |
| *unknown candidate id* | The review file comes from another folder. Always work in the same folder |
| Something went badly wrong | Copy the last good folder from `runs/` back and continue from there |







----------- Changes in review.xlsx ------------------------
if you change the decision in review.xlsx then only apply, for the class whose decision you changed. First close review.xlsx in Excel.

```
py -X utf8 -u mmdb_rules.py apply --class formula --reviewer "Aurela" 2>&1 | Tee-Object -FilePath "formula\apply_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
```

Replace formula with the class you edited. Apply does everything that depends on the decision:

imports the changed decision, so a rejected rule is switched off or an approved one is switched (back) on;
regenerates the queries;
writes a new after.xlsx for that class;
updates report.xlsx.

You don’t need to run prepare or mine again, because the proposals themselves haven’t changed.

Two things to keep in mind:

Precision sample. precision.xlsx stays as it is. It was drawn from the old after.xlsx. If the change removes or adds violations, some sampled rows may no longer exist, or new violations won’t be in the sample. For a small change that’s fine; just note it. If many violations change, draw a new sample with 
```
py mmdb_rules.py sample --class formula --force. 
```
That replaces your judgements for that class, so you’d judge it again.
Archive. round1-precision holds the state before the change. Archive again under a new label so the paper uses the right numbers, and note what you changed:

```
py mmdb_rules.py archive round1-revised --note "formula: changed decision on <proposal>"
```

The protocol allows this: decisions can be corrected before round 2, as long as you note which ones changed.