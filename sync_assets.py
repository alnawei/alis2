"""Backward-compatible CLI entrypoint delegating to scripts.sync_assets_cli."""

from __future__ import annotations

from scripts import sync_assets_cli as _cli

TARGET_REGIONS = list(_cli.TARGET_REGIONS)
create_client = _cli.create_client


def sync_all_accounts(return_log: bool = False):
    return _cli.sync_all_accounts(
        return_log=return_log,
        regions=TARGET_REGIONS,
        client_factory=create_client,
    )


if __name__ == "__main__":
    sync_all_accounts(return_log=False)
