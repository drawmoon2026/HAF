"""
告警管理器 (Phase 5)
支持: 钉钉 / 企业微信 / SMTP 邮件 / 通用 Webhook
配置: profiles/alert_config.yaml 或环境变量

环境变量:
  ALERT_DINGTALK_WEBHOOK  钉钉机器人 webhook URL
  ALERT_WECOM_WEBHOOK     企业微信机器人 webhook URL
  ALERT_WEBHOOK           通用 POST webhook URL
  ALERT_SMTP_HOST / PORT / USER / PASSWORD / TO
  ALERT_RATE_LIMIT        同一告警最短间隔秒数（默认 60）
  ALERT_MIN_LEVEL         最低触发级别 INFO/WARN/CRITICAL（默认 WARN）
"""
from __future__ import annotations

import asyncio
import logging
import os
import smtplib
import time
from dataclasses import dataclass, field
from email.mime.text import MIMEText
from enum import Enum
from typing import Dict, List, Optional

import httpx

logger = logging.getLogger(__name__)

_LEVEL_ORDER = {"INFO": 0, "WARN": 1, "CRITICAL": 2}


class AlertLevel(str, Enum):
    INFO = "INFO"
    WARN = "WARN"
    CRITICAL = "CRITICAL"


@dataclass
class AlertConfig:
    # 钉钉自定义机器人
    dingtalk_webhook: Optional[str] = None
    # 企业微信机器人
    wecom_webhook: Optional[str] = None
    # 通用 POST webhook
    generic_webhook: Optional[str] = None
    # SMTP 邮件
    smtp_host: Optional[str] = None
    smtp_port: int = 465
    smtp_user: Optional[str] = None
    smtp_password: Optional[str] = None
    smtp_to: List[str] = field(default_factory=list)
    # 同一 key 最短告警间隔（秒），防刷屏
    rate_limit_seconds: int = 60
    # 低于此级别的告警不发送
    min_level: AlertLevel = AlertLevel.WARN


class AlertManager:
    """
    非阻塞告警队列，后台异步分发到各渠道。
    用法:
        mgr = AlertManager()
        mgr.start()
        await mgr.alert(AlertLevel.CRITICAL, "Agent崩溃", "agent-01 掉线超过60秒")
    """

    def __init__(self, config: Optional[AlertConfig] = None):
        self._cfg = config or _load_config_from_env()
        self._last_alert: Dict[str, float] = {}
        self._queue: asyncio.Queue = asyncio.Queue()
        self._task: Optional[asyncio.Task] = None

    def start(self):
        """启动后台分发任务（在 asyncio 事件循环中调用）"""
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._worker())

    def stop(self):
        if self._task:
            self._task.cancel()

    async def alert(
        self,
        level: AlertLevel,
        title: str,
        body: str,
        key: str = "",
    ):
        """
        推入告警队列（非阻塞）。
        key: 频率限制 key，相同 key 在 rate_limit_seconds 内只发一次；
             留空则用 level+title 作为 key。
        """
        # 级别过滤
        if _LEVEL_ORDER[level] < _LEVEL_ORDER[self._cfg.min_level]:
            return

        # 频率限制
        rate_key = key or f"{level}:{title}"
        now = time.time()
        if now - self._last_alert.get(rate_key, 0) < self._cfg.rate_limit_seconds:
            logger.debug(f"Alert rate-limited: {rate_key}")
            return
        self._last_alert[rate_key] = now

        await self._queue.put((level, title, body))
        logger.info(f"[Alert] [{level}] {title}")

    # ------------------------------------------------------------------
    # 内部

    async def _worker(self):
        while True:
            try:
                level, title, body = await self._queue.get()
                await self._dispatch(level, title, body)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Alert dispatch error: {e}")

    async def _dispatch(self, level: AlertLevel, title: str, body: str):
        cfg = self._cfg
        tasks = []
        if cfg.dingtalk_webhook:
            tasks.append(_send_dingtalk(cfg.dingtalk_webhook, level, title, body))
        if cfg.wecom_webhook:
            tasks.append(_send_wecom(cfg.wecom_webhook, level, title, body))
        if cfg.generic_webhook:
            tasks.append(_send_generic_webhook(cfg.generic_webhook, level, title, body))
        if cfg.smtp_host and cfg.smtp_user and cfg.smtp_to:
            tasks.append(asyncio.to_thread(_send_email, cfg, level, title, body))

        if not tasks:
            logger.warning(
                f"No alert channels configured. [{level}] {title}: {body}"
            )
            return

        results = await asyncio.gather(*tasks, return_exceptions=True)
        for r in results:
            if isinstance(r, Exception):
                logger.error(f"Alert channel failed: {r}")


# ------------------------------------------------------------------
# 渠道实现

async def _send_dingtalk(webhook: str, level: AlertLevel, title: str, body: str):
    """钉钉自定义机器人 Markdown 消息"""
    emojis = {AlertLevel.INFO: "ℹ️", AlertLevel.WARN: "⚠️", AlertLevel.CRITICAL: "🚨"}
    emoji = emojis.get(level, "")
    payload = {
        "msgtype": "markdown",
        "markdown": {
            "title": f"[HAF] {title}",
            "text": (
                f"## {emoji} [{level.value}] {title}\n\n"
                f"{body}\n\n"
                f"> 来自 HAF 告警系统"
            ),
        },
    }
    async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
        resp = await client.post(webhook, json=payload)
        resp.raise_for_status()


async def _send_wecom(webhook: str, level: AlertLevel, title: str, body: str):
    """企业微信机器人 Markdown 消息"""
    content = f"**[{level.value}] {title}**\n{body}"
    payload = {"msgtype": "markdown", "markdown": {"content": content}}
    async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
        resp = await client.post(webhook, json=payload)
        resp.raise_for_status()


async def _send_generic_webhook(webhook: str, level: AlertLevel, title: str, body: str):
    """通用 POST webhook（JSON body）"""
    payload = {"level": level.value, "title": title, "body": body, "source": "HAF"}
    async with httpx.AsyncClient(trust_env=False, timeout=10) as client:
        resp = await client.post(webhook, json=payload)
        resp.raise_for_status()


def _send_email(cfg: AlertConfig, level: AlertLevel, title: str, body: str):
    """SMTP 邮件（在线程中运行，避免阻塞事件循环）"""
    msg = MIMEText(f"[{level.value}] {title}\n\n{body}", "plain", "utf-8")
    msg["Subject"] = f"[HAF Alert][{level.value}] {title}"
    msg["From"] = cfg.smtp_user
    msg["To"] = ", ".join(cfg.smtp_to)
    with smtplib.SMTP_SSL(cfg.smtp_host, cfg.smtp_port) as smtp:
        smtp.login(cfg.smtp_user, cfg.smtp_password)
        smtp.sendmail(cfg.smtp_user, cfg.smtp_to, msg.as_string())


# ------------------------------------------------------------------
# 配置加载

def _load_config_from_env() -> AlertConfig:
    smtp_to_raw = os.getenv("ALERT_SMTP_TO", "")
    return AlertConfig(
        dingtalk_webhook=os.getenv("ALERT_DINGTALK_WEBHOOK"),
        wecom_webhook=os.getenv("ALERT_WECOM_WEBHOOK"),
        generic_webhook=os.getenv("ALERT_WEBHOOK"),
        smtp_host=os.getenv("ALERT_SMTP_HOST"),
        smtp_port=int(os.getenv("ALERT_SMTP_PORT", "465")),
        smtp_user=os.getenv("ALERT_SMTP_USER"),
        smtp_password=os.getenv("ALERT_SMTP_PASSWORD"),
        smtp_to=[x.strip() for x in smtp_to_raw.split(",") if x.strip()],
        rate_limit_seconds=int(os.getenv("ALERT_RATE_LIMIT", "60")),
        min_level=AlertLevel(os.getenv("ALERT_MIN_LEVEL", "WARN")),
    )


def load_from_yaml(yaml_path: str) -> AlertManager:
    """从 YAML 文件加载告警配置，返回 AlertManager 实例"""
    import yaml
    with open(yaml_path) as f:
        data = yaml.safe_load(f) or {}
    a = data.get("alert", {})
    smtp = a.get("smtp", {})
    cfg = AlertConfig(
        dingtalk_webhook=a.get("dingtalk_webhook"),
        wecom_webhook=a.get("wecom_webhook"),
        generic_webhook=a.get("generic_webhook"),
        smtp_host=smtp.get("host"),
        smtp_port=smtp.get("port", 465),
        smtp_user=smtp.get("user"),
        smtp_password=smtp.get("password"),
        smtp_to=smtp.get("to", []),
        rate_limit_seconds=a.get("rate_limit_seconds", 60),
        min_level=AlertLevel(a.get("min_level", "WARN")),
    )
    return AlertManager(cfg)
