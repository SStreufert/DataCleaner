# DataCleaner
### Bridging Business Insight and Automated Data Pipelines

A common challenge in data engineering is the disconnect between business domain experts—who know what the data *should* look like—and the technical teams who write custom code to clean it. When new datasets arrive (whether sales exports, customer surveys, or vendor files), initial exploration and cleanup often happen in manual spreadsheets or custom Python scripts. This creates delays, manual errors, and custom script sprawl.

**DataCleaner fills this gap.** It provides an intuitive web interface for business users to interactively inspect, clean, and transform tabular data without writing code. Users define cleaning rules, instantly preview their impact, and refine the dataset in real time.

Every cleaning session generates four machine-readable artifacts:
1. **Cleaned Data** (CSV) — The transformed output dataset.
2. **Data Dictionary** (JSON) — A reusable rule set capture.
3. **Run Report** (JSON) — Comprehensive run metrics, distribution stats, and dropped row tracking.
4. **Audit Trail** (JSON) — A cell-level record of every change made during the run.

These artifacts bridge the gap between business users and data engineers. A business user's one-off cleanup session automatically produces a machine-readable blueprint for automated ETL pipelines, data governance, and full audit compliance.

![Source Data & Profiling](docs/images/01_source_profiling.png)

*Initial raw data view and comprehensive summary statistics*

---

## Action-Oriented Transformation Guide

DataCleaner supports 12 modular transformation actions. The table below outlines how to accomplish specific data cleaning goals, applicable data types, parameters, and auto-prefill features.

| If you want to... | Transformation Action | Applicable Data Types | Available Settings & Parameters | Visual Examples & Auto-Features |
| :--- | :--- | :--- | :--- | :--- |
| **Standardize text casing** | `change_case` | String / Text | `mode`: `lower`, `upper`, `title`, `sentence` | • `lower` ("acme corp")<br>• `upper` ("ACME CORP")<br>• `title` ("Acme Corp")<br>• `sentence` ("Acme corp") |
| **Convert column data type** | `convert_type` | Any | `data_type`: `integer`, `float`, `string`, `datetime`, `boolean` | Auto-populated from detected canonical type with live null-loss prediction. |
| **Remove column from output** | `drop_column` | Any | *None* | Excludes the entire column from the cleaned output. |
| **Remove rows with missing values** | `drop_null` | Any | *None* | Drops the entire row if this column cell is empty. |
| **Fill missing / blank values** | `fill_null` | Any / Numeric | `strategy`: `value` (custom value), `mean`, `median`, `mode` | Fill missing `CustomerID` with `"UNKNOWN"` or missing price with mean. |
| **Substitute sentinel / bad values** | `map_values` | String / Categorical | `mapping`: Dictionary or `key -> value` per line | e.g. `"999" -> "UNKNOWN"`<br>`"N/A" -> null` |
| **Regex search & replace** | `regex_replace` | String / Text | `pattern`, `replacement` | e.g. Pattern `[^\d]` $\rightarrow$ `""` (strips non-digits from phone numbers). |
| **Round numeric decimals** | `round` | Numeric (`integer`, `float`) | `decimals`: Integer (e.g. `2`) | `19.987` $\rightarrow$ `19.99` |
| **Cap or clean out-of-bound values** | `set_range` | Numeric, Datetime | `min`, `max`<br>`min_policy` / `max_policy`: `clip`, `null`, `value` | Auto-detects observed column min/max bounds.<br>• `clip`: `105` (max 100) $\rightarrow$ `100`<br>• `null`: `-5` (min 0) $\rightarrow$ `null` |
| **Remove leading/trailing space** | `trim` | String / Text | *None* | `" widget "` $\rightarrow$ `"widget"` |
| **Enforce regex pattern validation** | `validate_regex` | String / Text | `pattern`<br>`on_mismatch`: `flag`, `null`, `drop`, `replace` | Live preview showing match % and non-matching value samples. |
| **Restrict values to an allowed list** | `validate_values` | String / Categorical | `allowed` (one per line)<br>`on_mismatch`: `flag`, `null`, `drop`, `replace` | Auto-prefilled from data (case-grouped canonical values up to 50 distinct). |

### Handling Missing ("Null") Values
DataCleaner automatically treats `None`, `NaN`, `pd.NA`, empty strings (`""`), and whitespace-only text (such as `"   "`) as missing values. 

When configuring rules like value mappings (`map_values`), if you want to replace a sentinel value (such as `"999"` or `"N/A"`) with a missing value, type `null` as the replacement. For example, entering `"999" -> null` (or `{"999": null}` in JSON) tells DataCleaner to set that cell to null.

### Outlier & Remediation Policies Explained
* **`flag` (Default):** Retains the original cell value in the output data, but records a formal violation entry in the Run Report and Audit Trail for audit compliance.
* **`clip`:** Clamps out-of-bound numeric or datetime values to the exact minimum or maximum threshold.
* **`null`:** Replaces invalid or out-of-bound cell values with a missing (`null`) value.
* **`drop`:** Drops the entire row from the output dataset whenever a cell violates the rule.
* **`replace`:** Replaces invalid cells with a specified fallback string or value.

### Statistical Reference Guide
The **Summary stats** section under **1. Source** provides key distribution metrics to help inspect raw data before applying cleaning steps:

* **Raw Type:** The canonical type derived from the original source dtype (e.g., `object` → `string`, `int64` → `integer`).
* **Inferred Type:** The primary canonical type detected from the data (`integer`, `float`, `string`, `datetime`, `boolean`). Columns where **Raw Type** differs from **Inferred Type** are automatically highlighted for type coercion.
* **Min/Max:** The observed value range for numeric/datetime columns, or character length range (e.g., `3 / 15 (chars)`) for text columns.
* **Central Tendency (Mean / Median / Mode):**
  * **Mean:** Average numeric value.
  * **Median:** Middle value when ordered; robust against extreme outliers.
  * **Mode:** Most frequently occurring value.
* **Distribution & Spread (Numeric Only):**
  * **Std Dev (Standard Deviation):** Spread of data around the mean. Larger values indicate wider variance.
  * **Skewness:** Measure of asymmetry. A positive value implies a tail pointing right (high outliers), while a negative value implies a tail pointing left (low outliers). A value near `0` indicates symmetric data.
  * **Kurtosis:** Measure of "tailedness" or peak sharpness. High kurtosis indicates heavy tails or potential extreme outliers; low kurtosis indicates a flatter distribution.
* **Data Quality & Uniqueness:**
  * **Unique Values:** Total count of distinct values present (excluding nulls). Helps identify categorical, key, or low-variance columns.
  * **Null Count:** Absolute count and percentage of missing cells or recognized placeholder values (e.g., `"N/A"`, `""`, `NaN`).

---

## Quick Start (Run Locally)

DataCleaner runs locally on your machine with zero external cloud dependencies.

### Prerequisites
* **Python 3.10+**
* **Git**

### 1. Clone the repository
```bash
git clone https://github.com/SStreufert/DataCleaner.git
cd DataCleaner
```

### 2. Set up virtual environment
```bash
# Windows (PowerShell)
python -m venv .venv
.venv\Scripts\Activate.ps1

# macOS / Linux
# python3 -m venv .venv
# source .venv/bin/activate
```

### 3. Install dependencies
```bash
pip install -e ".[streamlit]"
```

### 4. Launch the Streamlit application
```bash
streamlit run src/datacleaner/ui/streamlit_app.py
```
Open your web browser to `http://localhost:8501`.

---

## Guided Walkthroughs

### Walkthrough 1: Cleaning a Messy Sales Export (Happy Path)

Let's walk through cleaning the bundled sample file [`data/messy_sales_transactions.csv`](data/messy_sales_transactions.csv), which contains common data quality defects:
* Mixed date formats (`2025-01-15`, `01/22/25`, `15-Feb-2025`) in `OrderDate`.
* Sentinel values (`N/A`, `999`) in `CustomerID`.
* Inconsistent casing (`widget`, `Widget`, `WIDGET`) and stray whitespace in `ProductName`.
* Negative quantities (returns mislabeled as sales) in `Quantity`.
* Exact duplicate order lines.

#### Step 1: Upload & Auto-Profile
In the sidebar, upload `data/messy_sales_transactions.csv`. Section **1. Source** displays dataset metrics (rows, columns, memory) and provides two interactive views wrapped in expanders:
*   **View records**: A paginated preview of the raw input data.
*   **Summary stats**: A detailed statistical profile of every column, including raw source types and inferred types (with coercion candidates highlighted), observed ranges, and distribution metrics (Mean, Median, Mode, Std Dev, Skewness, and Kurtosis).

#### Step 2: Define Cleaning Rules
Navigate to **2. Data Definitions**:
1. **Global Settings:** Check *Remove duplicate rows* and *Standardize column names*.
2. **Bulk-Apply Panel (Optional):** Use *Bulk-apply transformation* to select all string columns by type and apply `trim` followed by choosing `change_case` and applying Title Case.
3. **Per-Column Fine-Tuning:**
   * `OrderDate`: Add action `convert_type` to `datetime` (normalizes all formats to ISO YYYY-MM-DD).
   * `CustomerID`: Add action `fill_null` with value `"UNKNOWN"`, then add action `map_values` (`"999" -> "UNKNOWN"`).
   * `ProductName`: Add `trim`, then `change_case` (`title`).
   * `Quantity`: Add `set_range` with `Min = 0` and `Min Policy = null` (converts negative values to null), then add action `drop_null` to remove those rows.

![Data Definitions & Column Editors](docs/images/02_data_definitions_bulk.png)

*Expanded column editor showing rule chains*

#### Step 3: Preview Impact
Scroll to **3. Preview & Results**. DataCleaner executes a live dry-run:
* **Output Rows:** 11 (5 rows removed: 2 negative quantity rows converted to null and dropped, 1 missing quantity row dropped, and 2 duplicate order lines eliminated).
* **Impact & Transformations Matrix:** Displays per-column statistics and rule applications.

![Dry-Run Preview & Impact Matrix](docs/images/03_preview_impact_matrix.png)

*Live dry-run preview*

#### Step 4: Export Artifacts
Click **Generate Final Results & Artifacts** to produce and download:
* **`cleaned_*.csv`** — The cleaned 11-row CSV dataset.
* **`data_dictionary_*.json`** — The complete rule set for future reuse.
* **`report_*.json`** — Run statistics and execution metrics.
* **`audit_trail_*.json`** — Cell-by-cell modification trail.
* **`Save All (ZIP)`** — All 4 artifacts bundled in a single archive.

![Artifact Downloads](docs/images/04_artifact_downloads.png)

*Final results notice and ZIP / individual artifact download options*

---

### Walkthrough 2: Data Dictionary Reuse & Multi-Format ETL

DataCleaner enables complete pipeline automation across datasets and file formats:

1. **Save Rule Blueprint:** After defining cleaning rules for a dataset, click **Save Data Dictionary (JSON)** to export your configured `data_dictionary.json`.
2. **Load New Export:** Open a new DataCleaner session and upload next month's export (`messy_sales_transactions_nov2026.xlsx`).
3. **Upload Data Dictionary:** In the sidebar under *Data dictionary*, upload your saved `data_dictionary.json`.
    > Alternatively, upload the supplied `data_dictionary_messy_sales.json`
4. **Automated Application:** DataCleaner instantly maps all column semantics, data type conversions, value replacements, and validation rules to the new file.
    > Note: This file introduces some new problems for you to clean.
5. **Review & Export:** Inspect the live preview to verify the results, adjust rules for any newly introduced edge cases, and download final artifacts.

---

## Architecture & Design

DataCleaner is built around an extensible object-oriented cleaning architecture:

<a href="docs/architecture.md">
  <img src="docs/images/architecture_preview.png" width="600" alt="DataCleaner architecture diagram preview">
</a>

*Click the image above for the full-size diagram and detailed component descriptions in [docs/architecture.md](docs/architecture.md).*

* **`CleaningPipeline`:** A sequential executor managing pipeline steps (`StandardizedColumnName`, `EditDescriptions`, `TransformationStep`, `Duplicate`).
* **`TransformationStep`:** Applies each column's ordered transformation chain cell-by-cell. Transformations run in user-authored order, and drop rules (like `drop_null` and `validate_values` with drop policy) correctly see the results of earlier transformations in the same chain.
* **`DataDictionary`:** A Pydantic-validated source of truth holding column profiles, constraints, metadata, and ordered transformation chains. Uploaded dictionary files are applied by its `apply_upload` method — one apply policy: matching columns are overwritten (even blanks), non-matching ones are reported, and each column's raw type always comes from the currently loaded data file ([ADR 0007](docs/adr/0007-one-apply-policy-for-uploaded-dictionaries.md)).
* **`Transformation` & `Condition` Model:** Declarative, explicit cell-level operations replacing rigid cleaning scripts ([ADR 0002](docs/adr/0002-transformation-remediation-model.md)).
* **`Report` & `AuditTrail`:** Dual outputs separating execution metrics from pipeline execution ([ADR 0001](docs/adr/0001-pipeline-run-returns-cleaned-data.md)). The report reads its run statistics — rule violations, dropped rows, applied steps — from the core `RunStats` module, computed once per run from the audit trail ([ADR 0004](docs/adr/0004-run-stats-computed-once-in-core.md)).
* **`EngineAdapter` Protocol:** Abstraction layer decoupling pipeline logic from data processing backends. The pipeline holds the chosen engine and hands it to every step; `PandasAdapter` is the single implementation and the default ([ADR 0003](docs/adr/0003-engine-adapter-handed-to-steps.md); a second engine is on the [roadmap](ROADMAP.md)).
* **`DefinitionsSession`:** One owner for what the app remembers between screen updates — the loaded file, the DataDictionary, global settings, results, and their provenance — and for the three fresh-start transitions: new file upload, dictionary load, results generated ([ADR 0005](docs/adr/0005-definitions-session-ownership.md)).
* **`ACTION_FORMS`:** One table defining every transformation action the app can build — its label, its parameter widgets, and its build/seed/describe logic. The add, edit, bulk, and describe forms all read it, so adding an action is one row ([ADR 0006](docs/adr/0006-action-forms-table.md)).

---

## What's Next

I keep the full [roadmap](ROADMAP.md) in this repo. The short version:

* A second engine (DuckDB) behind the existing adapter interface, so bigger files don't mean a rewrite
* Deeper file format support, plus sample JSON and Parquet files to try it with
* A written answer to "why not just hand the file to Claude?" (short answer: both, for different jobs)

---

## Development & Testing

```bash
# Install development and testing dependencies
pip install -e ".[all,dev]"

# Run test suite
pytest

# Lint codebase
ruff check src tests

# Run type checker
mypy src --ignore-missing-imports
```

### Project Layout

```
src/
└── datacleaner/
    ├── __init__.py           # Package entry point & version
    ├── core/                 # Core domain logic
    │   ├── data_dictionary.py   # DataDictionary, ColumnProfile, ColumnConstraints
    │   ├── transformations.py   # Transformation, Condition, action constants & builders
    │   ├── suggestions.py       # Auto-coercion & allowed-values suggestion helpers
    │   ├── column_profiling.py  # ColumnProfilingStep (type inference & profile builder)
    │   ├── pipeline.py          # CleaningPipeline & PipelineStep hierarchy
    │   ├── steps.py             # TransformationStep & AuditTrail recording
    │   ├── run_stats.py         # RunStats — what one run changed (typed)
    │   └── report.py            # Report generation & statistical summaries
    ├── adapters/             # Data processing engine adapters
    │   └── pandas_adapter.py    # PandasAdapter implementation
    └── ui/                   # Streamlit web UI
        ├── streamlit_app.py     # Entry point & public API exports
        ├── app.py               # StreamlitUI single-page application interface
        ├── session.py           # DefinitionsSession — one owner of the session keys & transitions
        ├── upload.py            # Multi-format file uploader (CSV, Excel, Parquet, JSON)
        ├── dictionary_views.py  # Dictionary display & parsing helpers
        ├── runner.py            # Pipeline assembly, preview caching, display formatting
        ├── report_rows.py       # Report detail formatters
        ├── artifacts.py         # Serialization & ZIP archiving
        ├── transforms.py        # Per-column transformation list operations
        ├── transforms_ui.py     # Transformation widget handlers & callbacks
        ├── transformation_forms.py  # ACTION_FORMS — one table behind the add/edit/bulk/describe forms
        ├── panels.py            # Column context inputs & Bulk-apply panel
        └── formatting.py        # Display formatting utilities
```

## How This Was Built

I built DataCleaner with the AI tooling I use every day: OpenCode & Cline. 
Coding agents did much of the typing, and I reviewed every change, ran the
tests, and made the calls the agents couldn't. The ADRs and the glossary
exist for the same reason. Writing down the why means a decision doesn't 
live only in my head, and it means an agent picking the work up later starts
from the same page.

## Lessons Learned

### The plan never survives first contact

As with many projects, initial plans do not survive first contact. There were
a number of items and decisions I had not considered at the start. The UI
began as a five-step wizard and ended up a single page; a sample-file task
surfaced a pandas 3 bug in date parsing I had not planned for. Some of it
showed up as bugs, some as redesigns.

### Solving one problem can cost you another

In a few cases I made a decision to solve one problem, only to come back later
and revisit it because it had eliminated features I decided I wanted to keep.
Working out why the old decision had been made took longer than making it. The
dictionary-apply code was the clearest case: it had grown three different
implementations, one removed feature had left dead code behind, and nothing in
the repo explained the reasoning. Consolidating it into one policy
([ADR 0007](docs/adr/0007-one-apply-policy-for-uploaded-dictionaries.md))
fixed the code. The harder fix was process.

### Write down why, not just what

That experience is why the repo now has an ADR for every architectural
decision, a glossary that pins down what domain terms mean, and implementation
plans in docs/plans/. When I need to reassess an old decision, I read one page
instead of re-deriving the history from the commits.

### A messy sample file is a test suite

Building the deliberately messy sample file surfaced a real bug the existing
test suite had missed: pandas 3 silently dropped non-ISO date formats. Mess in
a fixture found it in minutes.

## License

[MIT](LICENSE)
