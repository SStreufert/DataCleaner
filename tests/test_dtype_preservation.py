"""Tests for dtype preservation in transformations."""

import warnings

import pandas as pd

from datacleaner.adapters.pandas_adapter import PandasAdapter
from datacleaner.core.data_dictionary import ColumnProfile, DataDictionary
from datacleaner.core.steps import TransformationStep
from datacleaner.core.transformations import Transformation
from datacleaner.ui.streamlit_app import change_case_transformation

# The default pandas engine, handed to direct step.apply calls.
ENGINE = PandasAdapter()


def test_change_case_preserves_string_dtype() -> None:
    """Test that change_case transformation preserves string dtype (doesn't convert to object)."""
    # Create test data with pandas string dtype
    df = pd.DataFrame({'text_col': ['hello', 'world', 'test']}, dtype='string')
    
    # Create data dictionary
    dictionary = DataDictionary()
    dictionary.add_profile(ColumnProfile(
        source_name='text_col', 
        data_type='string', 
        transformations=[change_case_transformation('upper')]
    ))
    
    # Apply transformation
    pipeline_step = TransformationStep()
    result_df = pipeline_step.apply(df.copy(), dictionary, ENGINE)
    
    # Verify dtype is NOT converted to object (the original bug)
    assert result_df['text_col'].dtype != 'object'
    # Verify values are transformed correctly
    assert list(result_df['text_col']) == ['HELLO', 'WORLD', 'TEST']
    # Verify it's still a string-like dtype
    assert pd.api.types.is_string_dtype(result_df['text_col'])


def test_change_case_preserves_categorical_dtype() -> None:
    """Test that change_case transformation preserves categorical dtype when possible."""
    # Create test data with categorical dtype
    df = pd.DataFrame({'text_col': pd.Categorical(['hello', 'world', 'test'])})
    
    # Create data dictionary
    dictionary = DataDictionary()
    dictionary.add_profile(ColumnProfile(
        source_name='text_col', 
        data_type='string', 
        transformations=[change_case_transformation('upper')]
    ))
    
    # Apply transformation
    pipeline_step = TransformationStep()
    result_df = pipeline_step.apply(df.copy(), dictionary, ENGINE)
    
    # Verify dtype is preserved (or at least not unnecessarily converted to object)
    # Note: For categorical data, the exact behavior may vary, but it shouldn't be forced to object
    assert result_df['text_col'].dtype != 'object' or df['text_col'].dtype == 'object'
    # Values must be transformed, not blanked out by an out-of-category cast
    assert list(result_df['text_col'].astype(str)) == ['HELLO', 'WORLD', 'TEST']


def test_change_case_on_categorical_no_pandas4_warning() -> None:
    """Regression: out-of-category categorical casts must not warn or destroy data.

    Casting case-changed values back to the original Categorical dtype emitted
    ``Pandas4Warning`` (a hard error from pandas 4) and, on pandas 3, silently
    replaced every value with NaN. The dtype is rebuilt with the union of the
    old and new categories instead.
    """
    df = pd.DataFrame({'text_col': pd.Categorical(['hello', 'world', 'test'])})

    # No data_type set, so the implicit type conversion does not run first and
    # the categorical dtype reaches the transformation restore path.
    dictionary = DataDictionary()
    dictionary.add_profile(ColumnProfile(
        source_name='text_col',
        transformations=[change_case_transformation('upper')]
    ))

    pipeline_step = TransformationStep()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        result_df = pipeline_step.apply(df.copy(), dictionary, ENGINE)

    out_of_category_warnings = [
        w for w in caught
        if issubclass(w.category, (DeprecationWarning, FutureWarning))
        and "categories" in str(w.message)
    ]
    assert out_of_category_warnings == []

    assert isinstance(result_df['text_col'].dtype, pd.CategoricalDtype)
    assert list(result_df['text_col'].astype(str)) == ['HELLO', 'WORLD', 'TEST']


def test_apply_series_transform_preserves_dtype_for_string_operations() -> None:
    """Test that _apply_series_transform preserves dtype for string operations."""
    pipeline_step = TransformationStep()
    
    # Test with string dtype
    series = pd.Series(['a', 'b', 'c'], dtype='string')
    transform = Transformation(type='change_case', params={'mode': 'upper'})
    profile = ColumnProfile(source_name='test_col', data_type='string')
    
    result = pipeline_step._apply_series_transform(series, transform, 'test_col', profile, engine=ENGINE)
    assert result.dtype == series.dtype
    
    # Test with categorical dtype
    series_cat = pd.Series(pd.Categorical(['a', 'b', 'c']))
    result_cat = pipeline_step._apply_series_transform(series_cat, transform, 'test_cat', profile, engine=ENGINE)
    # Should not be forced to object dtype
    assert result_cat.dtype != 'object'
    # Values must survive the dtype restoration, not become NaN
    assert list(result_cat.astype(str)) == ['A', 'B', 'C']


def test_fill_null_still_preserves_dtype() -> None:
    """Test that fill_null transformation still preserves dtype when appropriate."""
    pipeline_step = TransformationStep()
    
    # Test fill_null with value strategy (should preserve dtype)
    series = pd.Series([1, 2, 3, 4], dtype='int64')
    transform = Transformation(type='fill_null', params={'strategy': 'value', 'value': 99})
    profile = ColumnProfile(source_name='test_col', data_type='integer')
    
    result = pipeline_step._apply_series_transform(series, transform, 'test_col', profile, engine=ENGINE)
    assert result.dtype == series.dtype
    
    # Test fill_null with mean strategy on float series (should preserve float64)
    series_float = pd.Series([1.0, 2.0, 3.0, 4.0], dtype='float64')
    transform_mean = Transformation(type='fill_null', params={'strategy': 'mean'})
    profile_float = ColumnProfile(source_name='test_col', data_type='float')
    
    result_float = pipeline_step._apply_series_transform(series_float, transform_mean, 'test_col', profile_float, engine=ENGINE)
    assert result_float.dtype == series_float.dtype