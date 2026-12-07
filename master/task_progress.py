"""兼容原 Uvicorn 启动入口。"""
from biz_center.api.task_progress import app, router

__all__ = ["app", "router"]
