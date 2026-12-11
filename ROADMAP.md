# Roadmap

What I'd work on next, in roughly the order I'd work on it. Some of this is
partly built already, so each item says where it stands.

## 1. More engines

The pipeline talks to its data engine through one interface, the EngineAdapter
protocol ([ADR 0003](docs/adr/0003-engine-adapter-handed-to-steps.md)). Pandas
is the only implementation. DuckDB would take on files too big for memory and
open up SQL-style transformations, and Polars would add multicore speed.
Neither should require touching the pipeline or the cleaning steps. That was
the point of building the abstraction first: if the second adapter turns out
to be painful to add, the seam is wrong, and I'll fix the seam instead of
rewriting around it.

*Where this stands: not started, though the packaging already ships a duckdb
optional extra.*

## 2. More file formats, handled better

Two related gaps here. The first is depth: JSON upload leans on pandas
defaults, so it only handles flat, record-shaped files. JSON Lines, nested
documents (flattened on load), and keeping typed values intact instead of
having everything pass through a string cast on load would cover the JSON
files that actually show up in the wild: API exports and event logs. The
second is samples: the repo ships messy sample files for CSV and Excel only.
Sample JSON and Parquet files would let someone try the multi-format story end
to end, and they double as integration test fixtures.

*Where this stands: JSON and Parquet upload work for flat files; samples are
CSV and Excel only.*

## 3. Missing-value details

DataCleaner already treats a fixed set of placeholders (`""`, `NA`, `N/A`,
`NULL`, `null`, `NaN`, `-`) as missing everywhere, and the report counts them
as nulls. What it can't tell you yet is which forms it found and where.
"12 missing" and "12 missing, all N/A" are different problems; the second one
points at the upstream system that wrote the placeholders. Planned: a
per-column breakdown of the missing forms found, a configurable placeholder
list (`---` isn't covered today), and hints for fixing the value at the source
instead of cleaning it downstream.

*Where this stands: placeholder handling is built; the breakdown and
configurability are not.*

## 4. The full dictionary-mismatch story

When an uploaded data dictionary meets a file it wasn't written for, a few
things can happen. The handled cases: columns in both are overwritten (even
blanks), columns only in the data are kept, columns only in the dictionary are
reported as ignored, and every column's raw type is re-detected from the live
file, so drifted columns show up as conversion candidates
([ADR 0007](docs/adr/0007-one-apply-policy-for-uploaded-dictionaries.md)).
Still open: writing down the complete set of cases, and one product question I
haven't settled. Should columns that aren't in the dictionary get flagged as
ungoverned? My instinct is yes, but it changes what the cleaned output means,
so I want to think it through before building it.

*Where this stands: decisions are made and tested; the documentation and the
open question aren't.*

## 5. Why not just hand the file to an LLM?

Worth answering in the README because it's the first question a lot of people
will ask. The short answer: use both, for different jobs.

- The same dictionary applied to next month's export applies the same rules.
  An LLM re-interprets the file every time.
- Every change here is recorded with the rule that caused it. "Why is this
  cell null?" has an answer you can point to.
- The data stays on your machine, and re-running a dictionary costs nothing.

AI has a place in this workflow, just earlier: drafting a first-pass
dictionary from a sample file and a few column descriptions, or explaining why
a value looks wrong. That would make a good feature. AI suggests; the
deterministic engine applies.

*Where this stands: write-up pending.*

## 6. Parked: outlier detail

Nice to have, deliberately last. Deeper distribution detail starts to slide
from data cleaning into exploratory analysis, which is a different tool. The
middle ground, if I do it: suggest set_range bounds from the column's
distribution while the rule is being written.

## Also queued

- Schema versioning for saved dictionary files, so rule sets survive changes
  to the dictionary format between releases.
- More output destinations: Parquet export, direct database loads (PostgreSQL,
  Snowflake).
