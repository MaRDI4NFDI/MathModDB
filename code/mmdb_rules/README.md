# MathModDB validation rules: mined, expert-approved

`mmdb_rules.py` keeps the MathModDB validation checks as **rules** in `rules.json`, generates the SPARQL validation queries from them, and proposes **new rules** found in the MathModDB subgraph (`?item wdt:P1495 wd:Q6534265`). A proposal only becomes a rule after an expert approves it. Only the Python standard library is needed.


## In this repository

This folder holds the tool and the current rules. It is versioned with git, so the history of `rules.json` and `candidates.json` is the commit history.

| file | what it is |
|---|---|
| `rules.json` | the current rules: the single source of truth |
| `rules.initial.json` | the original 57 rules, the fixed baseline |
| `candidates.json` | every mined proposal and its decision (reviewer, date, note) |
| `mmdb_rules.py` | the tool (Python standard library only) |
| `MathModDB_validate.py` | the original hand-written checks, input to `init` |
| `queries/*.rq`, `MathModDB_validate_generated.py` | generated from `rules.json` by `build`/`apply`; do not edit by hand |
| `MAINTENANCE.md` | the regular curation cycle |

**License.** The code in this folder (`*.py`, `queries/*.rq`) is licensed under the MIT License, see `LICENSE`. The rule data (`rules.json`, `rules.initial.json`, `candidates.json`) falls under the CC BY 4.0 license of the MathModDB repository.

`violations/` holds the violation files (CSV) of each maintenance round, written by `validate --xlsx violations\violations_<date>_<time>.csv` and by `apply`, and committed as a record of what was found and fixed. Columns: `query` (class), `violationType` (rule), `itemLabel`, `item`, `relatedValueLabel`, `relatedValue`, `detail`. The labels are the English labels on the portal (empty where there is none). Files from before December 2026 have no label columns.

The other Excel files, logs, `log.json`, the label cache `labels.json`, the class folders and `runs/` are written by the tool on your machine and are not committed (see `.gitignore`).

`rules.json` changes with every review round. When rules are used in an experiment or a benchmark, cite the commit or tag of `rules.json`, not just the file.

```
MathModDB_validate.py ──init──▶ rules.json ──build──▶ queries/*.rq, MathModDB_validate_generated.py
                                   ▲    │
                          approve  │    └──mine──▶ candidates.json ──review──┘
```

## Workflow: two commands per round

Run everything from this folder. Per class, the tool uses a subfolder (`academic_discipline`, `computational_task`, `formula`, `mathematical_model`, `quantity`, `quantity_kind`, `research_problem`).

**First run after cloning:** the class folders are not in the repository (git ignores them, see `.gitignore`). Create them once before the first logged command, because `Tee-Object` does not create folders:

```powershell
New-Item -ItemType Directory -Force -Path academic_discipline, research_problem, mathematical_model, formula, computational_task, quantity, quantity_kind
```

On Linux or macOS: `mkdir -p academic_discipline research_problem mathematical_model formula computational_task quantity quantity_kind`.

The commands below run in **PowerShell**. Each command shows its output on screen and also saves it in a log file with the date and time in its name, for example `academic_discipline\prepare_2026-11-13_1523.log`.

**One class** (here Academic Discipline; for another class, replace `academic_discipline` in both places):

```powershell
py -X utf8 -u mmdb_rules.py prepare --class academic_discipline 2>&1 | Tee-Object -FilePath "academic_discipline\prepare_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
#   -> open academic_discipline\review.xlsx, choose approve / reject / defer in "decision", save, close Excel
py -X utf8 -u mmdb_rules.py apply --class academic_discipline --reviewer "Aurela" 2>&1 | Tee-Object -FilePath "academic_discipline\apply_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
```

**All classes** (the log goes into the main folder):

```powershell
py -X utf8 -u mmdb_rules.py prepare 2>&1 | Tee-Object -FilePath "prepare_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
#   -> fill in the decisions in each <class>\review.xlsx, save, close Excel
py -X utf8 -u mmdb_rules.py apply --reviewer "Aurela" 2>&1 | Tee-Object -FilePath "apply_$(Get-Date -Format yyyy-MM-dd_HHmm).log"
```

What the parts do:
- `-X utf8`: no errors with special characters in labels.
- `-u`: progress lines appear immediately instead of in bursts.
- `2>&1`: error messages go into the log too.
- `Tee-Object`: shows the output and writes the log file.

The class folder must exist before the first logged run, because `Tee-Object` does not create folders. If it is missing, create it once, e.g. `mkdir academic_discipline`.

`--class` accepts the folder name (`academic_discipline`), the class name (`"Academic Discipline"`) or the QID (`Q60231`). It can be repeated to run several classes, e.g. `--class formula --class quantity`.

The log files are the complete console output, useful for checking mining times or errors later. The violation counts per run are also kept in `log.json`, which `report.xlsx` uses.

**`prepare`** mines the class(es). For each class it writes:

| file | content |
|---|---|
| `<class>/review.xlsx` | **all** proposals of the class: undecided first, then earlier decisions, prefilled |
| `<class>/before.xlsx` | violations with the current rules |
| `<class>/initial.xlsx` | violations with the original 57 rules (`rules.initial.json`), the fixed baseline |

`prepare` does not overwrite a `review.xlsx` that contains decisions you have not applied yet. It tells you to run `apply` first.

**`apply`** imports `review.xlsx`, rebuilds `queries/` and `MathModDB_validate_generated.py`, writes `<class>/after.xlsx` and `violations/violations_<date>_<time>.csv` (all violations under the new rules), and updates `report.xlsx`.

**Changing your mind** is done in the same file. Change a decision in `review.xlsx` and run `apply` again:
- reject → approve: the rule is created or extended.
- approve → reject: the mined rule is disabled, or the added values are removed again.
- edited `values` on an approved row: the rule is updated.

Rows you leave unchanged are skipped ("unchanged").

**`review.xlsx` columns to fill in:**
- `decision`: approve / reject / defer;
- optionally `note` and `values`;
- optionally `reason`: `INTENDED` with approve, `DATA-ERROR` or `IRRELEVANT` with reject, `UNSURE` with defer. Only the decision changes the rules; reasons are only counted in `report` and `agreement` (see MAINTENANCE.md, section 5).

**`report`** (also run by `apply`) writes `report.xlsx` with four sheets:
- *classes*: size, proposals, approval rate, rules, coverage (initial vs. now), violations (initial rules / before / after), precision;
- *proposals*: per class and proposal type, with decisions;
- *rules*: per class, kind and origin;
- *data errors*: not used any more (it listed proposals rejected with a reason code); wrong data shows up as violations in `validate`.

## Evaluation helpers (see MAINTENANCE.md, section 7)

```powershell
py mmdb_rules.py sample --n 20                 # <class>\precision.xlsx: random violations to judge (real-error / false-alarm / unsure)
py mmdb_rules.py prepare --second-copy         # also an empty <class>\review_second.xlsx for an optional second reviewer
py mmdb_rules.py agreement                     # agreement.xlsx: % agreement and Cohen's kappa, review.xlsx vs review_second.xlsx
py mmdb_rules.py archive round1-applied        # copy everything into runs\<date>_round1-applied\ (no git needed)
```

**Coverage** is the share of a class's statements (and of its properties) that at least one rule checks. *instance of* and *community* are not counted. The statement counts come from the last `prepare` or `mine` run.

## Single steps (for fine control)

```bash
py mmdb_rules.py mine --class formula                  # only propose
py mmdb_rules.py export-review some.xlsx               # pending + deferred of all classes
py mmdb_rules.py import-review some.xlsx --reviewer "Your Name"
py mmdb_rules.py review --reviewer "Your Name"         # decide in the terminal instead of Excel
py mmdb_rules.py build --standalone MathModDB_validate_generated.py
py mmdb_rules.py validate --class formula --xlsx formula.xlsx
py mmdb_rules.py status
```

## Rules

`init` turned the 57 checks of `MathModDB_validate.py` into 57 rules. None needed a raw-SPARQL fallback. Each rule has one of these kinds:

| kind | meaning | example |
|---|---|---|
| `value_type` | value must be an instance of one of `allowed_classes` | model `contains` → model or formula |
| `qualifier_values` | qualifier value must be in `allowed_values`, optionally only when the value is of `value_classes` | `object has role` on formula-valued `contains` |
| `literal` | value must be a literal | `has defining formula` |
| `co_occurrence` | two properties both present or both absent | P989 / P983 |
| `forbidden_value_class` | value must not be an instance of these classes | quantity kind `specialized by` quantity kind |
| `required_property` | every item must have the property, optionally with one of `required_values` | every formula has *MaRDI profile type* = *MaRDI formula profile* |
| `max_count` | at most `max` statements of the property per item | at most one *defining formula* |
| `requires` | an item with `property` must also have `then_property` | *defining formula* → *in defining formula* |
| `qualifier_required` | every `property` statement must have the `qualifier`, optionally only when the value is of `value_classes` | every `approximated by` needs an `assumes` qualifier |
| `custom` | raw SPARQL block, kept verbatim | for checks the other kinds can't express |

Rules you know you want can be added directly, without mining. `--class all` adds the rule to every class:

```powershell
py mmdb_rules.py add-rule required --class formula --property P1460 --value Q...   # profile type with that value
py mmdb_rules.py add-rule requires --class formula --property P989 --then P983    # defining formula -> in defining formula
py mmdb_rules.py add-rule max      --class formula --property P989 --max 1        # at most one defining formula
py mmdb_rules.py add-rule qualifier --class all --property P1655 --qualifier P1674   # every approximated by needs an assumes qualifier, in every class
```

Run each command once (a second run adds a duplicate rule). `--value-class` restricts a `qualifier` rule to statements whose value is of the given classes. Manual rules are marked `"origin": "manual"` and never appear in `review.xlsx`. Run `apply` afterwards: it rebuilds the queries and writes the violations to `<class>/after.xlsx` and `violations/`. To switch a manual rule off, set `"enabled": false` in `rules.json` and run `build`. The step-by-step procedure is in MAINTENANCE.md, section 6.

## What `mine` proposes

For each MathModDB class, `mine` reads every item-valued statement and every qualifier, then compares them with the rules:

- **New rule (property):** a property is used on a class but no `value_type` rule covers it. The proposed allowed classes are the value classes that together cover most statements. Rare remaining values are listed as *would-be violations*.
- **New rule (qualifier):** a qualifier is used but no rule covers it. The proposal contains the observed values, plus a value-class condition if the qualifier only appears with one kind of value.
- **Extend rule:** a value class or qualifier value is not allowed by an existing rule but occurs systematically. Either it is a legitimate extension (approve) or a systematic data error (reject, then fix the data).

Besides values, `mine` also looks at **which properties items have**:

- **Required property:** at least `required_min_share` (50 %) of the items have it. If at least `dominant_value_share` (90 %) of them share one value, that value is proposed too (e.g. the MaRDI profile type).
- **At most one:** at least `max_one_min_share` (90 %) of the items with the property have exactly one statement.
- **P requires Q:** at least `requires_min_confidence` (90 %) of the items with P also have Q. Pairs where P or Q is on almost every item are skipped, because a required rule fits better there.
- *At most one* and *requires* are only proposed for properties used on at least `structure_min_items` (10) items **and** at least `structure_min_share` (10 %) of the class. Without this, the many identifiers imported from Wikidata that sit on only 2–3 items produce thousands of proposals.

When mining runs again, for example after you change these settings, pending proposals that are no longer found are removed. Decided and deferred ones are always kept.

**Every value pattern is proposed** with the default `min_support: 1`, `min_items: 1`, `min_share: 0`. Patterns seen fewer than `rare_below` (3) times are marked `[rare]`. A new rule starts with the frequent values. Rare values come as separate *extend* proposals in the next round, so each one gets its own decision.

If your `rules.json` was created before this version, set these three values in `settings.mining` to review every pattern: `"min_support": 1, "min_items": 1, "min_share": 0`. New settings are added automatically with their defaults.

Decisions are stored in `candidates.json`, with reviewer, date and note. A decided proposal is not reopened by mining; you change it in `review.xlsx` instead. Approved rules are marked `"origin": "mined"`, and extensions are recorded in the rule's `history`.

## Notes

- The generated queries are equivalent to the original ones. They were tested on random synthetic graphs, where they return exactly the same violations. Queries now use `SELECT DISTINCT`, so duplicate rows are gone. Since December 2026 they also return the English labels of `item` and `relatedValue` (`OPTIONAL`, so the violations found are the same).
- `settings.exclude_properties` lists properties that are never proposed (default: `P31` instance of, `P1495` community, `P1460` MaRDI profile type). Add more if they show up as noise.
- Qualifiers with free-text values (names, labels in other languages) are not proposed: a literal qualifier is only proposed if it has few distinct values that repeat.
- Mining runs many small queries: one per property and batch of 200 items. If a query times out, the batch is halved automatically. Use `--batch 25` to start smaller, or `--timeout` to wait longer per query.
