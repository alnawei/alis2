"""Backward-compatible facade re-exporting bot.handlers.traffic."""

from bot.handlers.traffic import (
    REFRESH_CALLBACK,
    fetch_server_total_traffic,
    generate_traffic_summary,
    get_progress_bar,
    process_refresh_traffic,
    router,
    show_traffic_report,
)

# Historical callback constant preserved for compatibility: refresh_traffic_report
__all__ = [
    "router",
    "REFRESH_CALLBACK",
    "get_progress_bar",
    "fetch_server_total_traffic",
    "generate_traffic_summary",
    "show_traffic_report",
    "process_refresh_traffic",
]
