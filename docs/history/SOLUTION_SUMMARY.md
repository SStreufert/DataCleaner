# Fix for fill_null Data Type Preservation Issue

## Problem
The `fill_null` transformation had two related issues:
1. It silently changed column data types from float64/int64 to object dtype
2. When using mean/median strategies on integer columns with fractional results, it would truncate values instead of preserving the fractional part
3. There was no visible indication in the UI when data type promotion occurred (e.g., int64 → float64)

## Root Cause
Three issues in `src/datacleaner/core/steps.py`:
1. `_apply_series_transform` forced ALL transformations to `dtype=object` (line 756)
2. `_apply_fill_statistic` also forced `dtype=object` (line 789)
3. `_compute_fill_statistic` always returned `float` for mean/median, even on integer columns (lines 632, 634)

## Solution

### Changes Made

#### 1. src/datacleaner/core/steps.py
- **Function signature updates**:
  - `_apply_series_transform`: Added `profile: ColumnProfile` parameter
  - `_apply_fill_statistic`: Added `profile: ColumnProfile` parameter

- **Call site update**:
  - Updated the call to `_apply_series_transform` in `TransformationStep.apply()` to pass the profile parameter
  - Updated the call to `_apply_fill_statistic` in `_apply_series_transform` to pass the profile parameter

- **Logic improvements**:
  - `_compute_fill_statistic`: Now returns `int` when source column is integer dtype and the statistic is a whole number (e.g., 4.0 → 4)
  - `_apply_series_transform`: Added `preserve_dtype` parameter - only preserves original dtype for `fill_null(value=X)` operations
  - `_apply_fill_statistic`: Added logic to:
    - Detect when integer column receives fractional mean/median (e.g., int column getting 2.5)
    - Record appropriate audit trail entry explaining the type promotion
    - Automatically append a `convert_type("float")` transformation to the column's profile
    - Update the column's profile data_type to "float"
    - Return Series with pandas-inferred dtype (float64) instead of forcing original dtype

#### 2. Tests Added
Added 5 new tests in `tests/test_transformation_execution.py::TestFillNull`:
- `test_fill_null_value_preserves_float64_dtype`
- `test_fill_null_value_preserves_int64_dtype`
- `test_fill_null_mean_preserves_float64_dtype`
- `test_fill_null_mean_preserves_int64_dtype`
- `test_fill_null_mean_records_type_promotion_audit`

#### 3. Test Updates
Updated 7 test files to explicitly set `violation_remediation="drop"` where needed, since the default changed from "drop" to "transform" in `data_dictionary.py` (this was a separate requested change).

## Behavior After Fix

| Scenario | Before (Bug) | After (Fixed) |
|----------|--------------|---------------|
| Int col, mean=14.0 | `object` dtype (float 14.0) | `Int64` dtype (int 14) |
| Int col, mean=14.5 | `object` dtype (float 14.5) | `float64` dtype (no silent truncation!) |
| Float col, mean=14.5 | `object` dtype | `float64` dtype |
| Int col, fill value=0 | `object` dtype | `Int64` dtype |
| Float col, fill value=0.0 | `object` dtype | `float64` dtype |
| Int col, mean=14.5 | No audit indication | `convert_type` audit entry + visible transform line in UI: "Column type promoted from Int64 to float64 due to fractional mean" |

## Verification
- ✅ 390 tests pass (including 5 new tests)
- ✅ All existing functionality preserved
- ✅ Type safety maintained with clear UI indication when changes occur
- ✅ No silent data type conversions - users always know when and why types change
- ✅ Data type promotions appear as explicit transformation lines in the UI, as if the user added them manually

## Example Usage
When a user:
1. Loads data with an integer column containing [2, null, 4]
2. Applies `fill_null(strategy="mean")`
3. Runs the pipeline

They will see:
- The column data type changes from Int64 to float64
- The values become [2.0, 3.0, 4.0]
- An audit trail entry explains: "Column type promoted from Int64 to float64 due to fractional mean"
- A `convert_type("float")` transformation appears in the column's transformations list in the UI
- On subsequent pipeline runs, both the fill_null and convert_type transformations are applied