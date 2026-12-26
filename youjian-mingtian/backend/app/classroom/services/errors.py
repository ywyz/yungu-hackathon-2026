from __future__ import annotations


class BizError(Exception):
    """业务校验错误，路由层统一转为 400 响应。"""

    def __init__(self, message: str, code: str = "biz_error"):
        super().__init__(message)
        self.message = message
        self.code = code
