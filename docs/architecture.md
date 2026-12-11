# DataCleaner Architecture

High-level architecture of DataCleaner: how a raw upload flows through the
Streamlit UI into the core cleaning pipeline and out to the four run artifacts.

![DataCleaner architecture diagram](images/architecture.png)

The rendered PNG above lives at `docs/images/architecture.png` and is embedded in
the README. The Mermaid source below is the editable source of truth — update it
first, then regenerate the PNG (see [Regenerating the PNG](#regenerating-the-png)).

```mermaid
---
title: DataCleaner High-Level Architecture
---
flowchart TB
    %% ============ Ingestion ============
    subgraph ING["Ingestion"]
        direction LR
        UPLOAD["Multi-format file upload<br/>ui/upload.py<br/>(CSV, Excel, Parquet, JSON)"]
        DICTUP["Data dictionary upload → DataDictionary.apply_upload<br/>core/data_dictionary.py<br/>(JSON)"]
    end

    %% ============ Streamlit UI ============
    subgraph SUI["Streamlit UI"]
        direction TB
        APP["StreamlitUI single-page app<br/>ui/streamlit_app.py, ui/app.py"]
        SESS["DefinitionsSession — one owner of the session keys<br/>ui/session.py<br/>(new upload · dictionary load · results generated; ADR 0005)"]
        PANELS["Column context panels and bulk apply<br/>ui/panels.py, ui/transforms_ui.py"]
        FORMS["ACTION_FORMS — one table per action:<br/>label, parameter widgets, build/seed/describe<br/>ui/transformation_forms.py<br/>(add / edit / bulk / describe all read it; ADR 0006)"]
        PROFILE["Column profiling and rule suggestions<br/>core/column_profiling.py, core/suggestions.py"]
        RUNNER["Preview and final-run orchestration<br/>ui/runner.py<br/>(pipeline assembly, cached preview, display formatting)"]
    end

    %% ============ Core Pipeline ============
    subgraph CORE["Core Pipeline"]
        direction TB
        DICT["DataDictionary<br/>core/data_dictionary.py<br/>Pydantic-validated source of truth:<br/>profiles, constraints, ordered transformations"]
        PIPE["CleaningPipeline<br/>core/pipeline.py<br/>(ordered PipelineStep execution)"]
        STEPS["PipelineStep chain — core/steps.py<br/>1. StandardizedColumnName<br/>2. EditDescriptions<br/>3. TransformationStep<br/>4. Duplicate"]
        TMODEL["Transformation and Condition model<br/>core/transformations.py<br/>cell-level, condition-guarded operations;<br/>type conversion and validate_* constraint<br/>checks run as transformations (ADR 0002)"]
        ADAPTER["EngineAdapter protocol — core/execution.py<br/>PandasAdapter — adapters/pandas_adapter.py<br/>is the default engine (DuckDB planned)"]
    end

    %% ============ Reporting & Artifacts ============
    subgraph ART["Reporting and Artifacts"]
        direction TB
        AUDIT["AuditTrail — core/steps.py<br/>(cell-level record of every change)"]
        RUNSTATS["RunStats — core/run_stats.py<br/>(what the run changed, computed once<br/>from audit trail + steps + dictionary (ADR 0004))"]
        REPORT["Report — core/report.py<br/>(run metrics, distributions, warnings)<br/>generated separately from execution (ADR 0001)"]
        EXPORT["Artifact serialization and ZIP<br/>ui/artifacts.py"]
        OUT1["Cleaned data<br/>(CSV / Excel / Parquet / JSON)"]
        OUT2["Data dictionary<br/>(JSON)"]
        OUT3["Run report<br/>(JSON)"]
        OUT4["Audit trail<br/>(JSON)"]
    end

    %% ============ Data flow ============
    UPLOAD -- "raw DataFrame" --> APP
    APP --> SESS
    PANELS --> SESS
    APP --> PANELS
    PANELS --> FORMS
    FORMS -- "renders, builds, seeds, describes" --> PANELS
    PANELS -- "rule edits" --> DICT
    PROFILE -- "profiles and suggestions" --> DICT
    DICTUP -- "dictionary JSON" --> DICT
    DICT -. "column rules for editing" .-> PANELS
    APP -- "preview / generate final results" --> RUNNER
    RUNNER -- "builds pipeline, adds steps" --> PIPE
    PIPE -- "hands the chosen engine to every step" --> STEPS
    DICT -- "drives transformations" --> STEPS
    STEPS -- "column operations via engine.is_missing / convert_column / parse_boolean" --> ADAPTER
    STEPS -- "records every change" --> AUDIT
    PIPE -- "CleanedData" --> RUNNER
    AUDIT -- "raw entries" --> RUNSTATS
    RUNNER -- "builds RunStats once (audit, steps, dictionary)" --> RUNSTATS
    RUNSTATS -- "violations, dropped rows, step list" --> REPORT
    RUNNER -- "cleaned frame + RunStats" --> REPORT
    RUNNER -- "cleaned data and audit trail" --> EXPORT
    REPORT -- "report" --> EXPORT
    DICT -- "saved rule set" --> EXPORT
    EXPORT --> OUT1
    EXPORT --> OUT2
    EXPORT --> OUT3
    EXPORT --> OUT4

    classDef ingestion fill:#DBEAFE,stroke:#1D4ED8,color:#1E3A8A
    classDef ui fill:#DCFCE7,stroke:#15803D,color:#14532D
    classDef core fill:#FEF3C7,stroke:#B45309,color:#78350F
    classDef report fill:#F3E8FF,stroke:#7E22CE,color:#581C87
    classDef output fill:#F1F5F9,stroke:#475569,color:#0F172A
    class UPLOAD,DICTUP ingestion
    class APP,SESS,PANELS,FORMS,PROFILE,RUNNER ui
    class DICT,PIPE,STEPS,TMODEL,ADAPTER core
    class AUDIT,RUNSTATS,REPORT,EXPORT report
    class OUT1,OUT2,OUT3,OUT4 output
```

## Component legend

| Subgraph | Modules | Responsibility |
| --- | --- | --- |
| **Ingestion** | `ui/upload.py`, `core/data_dictionary.py` | Accept CSV / Excel / Parquet / JSON data files and previously saved data-dictionary JSON. Uploaded dictionaries are applied by `DataDictionary.apply_upload` — one apply policy on the model (ADR 0007). |
| **Streamlit UI** | `ui/streamlit_app.py`, `ui/app.py`, `ui/session.py`, `ui/panels.py`, `ui/transforms_ui.py`, `ui/transformation_forms.py`, `ui/runner.py`, `core/column_profiling.py`, `core/suggestions.py` | Profile columns, collect cleaning rules, preview impact, and orchestrate the final run. `ACTION_FORMS` (`ui/transformation_forms.py`) is the single table behind the add / edit / bulk / describe transformation forms — adding a UI action is one row (ADR 0006). `DefinitionsSession` is the single owner of the app's session keys and lifecycle transitions. The **Summary Stats** table in the Source step compares detected raw types with inferred types to highlight potential type-coercion candidates. |
| **Core Pipeline** | `core/pipeline.py`, `core/steps.py`, `core/transformations.py`, `core/data_dictionary.py`, `core/execution.py`, `adapters/pandas_adapter.py` | Run the ordered `PipelineStep` chain guided by the `DataDictionary`; the pipeline hands its engine (pandas by default) to every step, and the steps run cell-level operations through it. |
| **Reporting and Artifacts** | `core/report.py`, `core/run_stats.py`, `core/steps.py` (`AuditTrail`), `ui/artifacts.py` | Produce the four run artifacts — cleaned data, data dictionary JSON, run report, audit trail — bundled in a download ZIP. `RunStats` computes what the run changed once, from the audit trail, the applied steps, and the dictionary; the Report and the preview screens read it. |

## Key design decisions

- **`DataDictionary` as source of truth.** Profiling, rule suggestions, manual
  edits, and uploaded dictionary files all converge on one Pydantic-validated
  dictionary that drives pipeline behavior.
- **Report separated from execution.** `CleaningPipeline.run` returns the cleaned
  frame; `Report.generate` builds the report afterwards
  ([ADR 0001](adr/0001-pipeline-run-returns-cleaned-data.md)). The report reads
  its run statistics — violations, dropped rows, applied steps — from the core
  `RunStats` module, computed once per run
  ([ADR 0004](adr/0004-run-stats-computed-once-in-core.md)).
- **Declarative transformation model.** Constraint checking and type conversion
  are expressed as `validate_*` / conversion transformations inside
  `TransformationStep`, each optionally guarded by a cell-level `Condition`
  ([ADR 0002](adr/0002-transformation-remediation-model.md)). The standalone
  `TypeConversion` step class remains for compatibility but is folded into the
  transformation chain; `ConstraintValidation` lives on as the `validate_*`
  transformations' flag/drop policies.
- **Engine seam.** The pipeline holds the chosen engine and hands it to every
  step's `apply` — there is no global. `adapters/pandas_adapter.py` is the
  single implementation and the default; DuckDB remains the planned second
  engine ([ADR 0003](adr/0003-engine-adapter-handed-to-steps.md)).
- **One owner for the definitions session state.** UI modules touch session
  state only through `DefinitionsSession` (`ui/session.py`)
  ([ADR 0005](adr/0005-definitions-session-ownership.md)); results-freshness
  tracking is folded into it, and `ui/runner.py` receives its pipeline
  settings as parameters instead of reading session state.
- **One table for the transformation forms.** The add / edit / bulk / describe
  paths render, build, seed, and describe through `ACTION_FORMS`
  (`ui/transformation_forms.py`)
  ([ADR 0006](adr/0006-action-forms-table.md)); the pure factories live beside
  the model in `core/transformations.py`, and the disabled Condition editor
  was removed rather than kept on standby.
- **TransformationStep uses a single interpreter pass.** Transformations
  run in the user-authored order: a cell is processed by each transformation
  in sequence, and drop decisions are collected as rows are processed rather
  than in separate passes. This fixes the rule ordering limitation that
  previously prevented conditions from being edited in the UI.

## Regenerating the PNG

The PNG is rendered from the Mermaid source above with
[@mermaid-js/mermaid-cli](https://github.com/mermaid-js/mermaid-cli) (Node.js
required; the first run downloads the package and a Chromium build):

```powershell
# 1. Extract the mermaid block to a temporary .mmd file
$md = Get-Content docs/architecture.md -Raw
[regex]::Match($md, '(?s)```mermaid\r?\n(.*?)\r?\n```').Groups[1].Value |
  Set-Content -Encoding utf8NoBOM "$env:TEMP\architecture.mmd"

# 2. Render the PNG (width 1600, 2x scale, white background)
npx -y @mermaid-js/mermaid-cli -i "$env:TEMP\architecture.mmd" `
  -o docs/images/architecture.png --size 1600 -s 2 -b white

# 3. Generate the shorter preview image for README.md
python -c "from PIL import Image; img = Image.open('docs/images/architecture.png'); preview = img.crop((0, 0, img.size[0], 1300)); preview.save('docs/images/architecture_preview.png')"
```

Commit the updated `docs/architecture.md`, `docs/images/architecture.png`, and `docs/images/architecture_preview.png`
together so they never drift apart.
