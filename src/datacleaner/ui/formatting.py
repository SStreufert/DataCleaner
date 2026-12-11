"""Small display formatting helpers for the Streamlit UI."""

from __future__ import annotations


def format_memory_usage(bytes_value: int) -> str:
    """Format memory usage in a user-friendly way with appropriate units."""
    if bytes_value < 1024:
        return f"{bytes_value} B"
    elif bytes_value < 1024 ** 2:
        return f"{bytes_value / 1024:.2f} KB"
    elif bytes_value < 1024 ** 3:
        return f"{bytes_value / (1024 ** 2):.2f} MB"
    else:
        return f"{bytes_value / (1024 ** 3):.2f} GB"
