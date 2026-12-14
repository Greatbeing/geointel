"""HTTP API 层（可选依赖 fastapi）。"""

from geointel.api.app import HAS_FASTAPI, create_app

__all__ = ["create_app", "HAS_FASTAPI"]
