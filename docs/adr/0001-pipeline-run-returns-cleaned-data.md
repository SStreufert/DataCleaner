# CleaningPipeline.run returns CleanedData; Report is generated separately

The feature spec contradicted itself on the pipeline's return contract — one place said `run(input) -> CleanedData`, the "API contracts" section said `run` returns a tuple `(CleanedData, Report)`. We chose the single-value contract: `CleaningPipeline.run(input) -> CleanedData`, with report generation as a separate `Report.generate(cleaned, dictionary)` call.

Rationale: keeping the pipeline single-purpose makes the core interface stable for the Pandas and DuckDB adapters, and decouples "did the cleaning succeed" from "how do we document it." The UI (ticket 08) composes both. A tuple return would force every pipeline consumer to unpack, and would have coupled step ordering to report concerns.
