"""兼容原 Uvicorn 启动入口。"""
from biz_center.api.knowledge import app, router

__all__ = ["app", "router"]
