"""Backward-compatible CLI entrypoint delegating to scripts.clean_business_cli."""

from scripts.clean_business_cli import clean_ghost_instances

__all__ = ["clean_ghost_instances"]

if __name__ == "__main__":
    clean_ghost_instances()
