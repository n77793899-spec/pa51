"""LLM 客户端：OpenAI 兼容接口（Ollama / llama.cpp / vLLM / 云端 API）与 Mock 实现。

B0 基线只需要一个能力：给一条事件，让模型输出路由决策 JSON。
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

from ..schema import ROUTES, Event, estimate_tokens

ROUTER_SYSTEM_PROMPT = """你是一个 Personal Agent 的事件路由器。给定一条来自个人设备或办公系统的事件，判断应如何处理：
- notify：必须立刻提醒用户（紧急、涉及风险，或明确找用户）
- digest：不紧急，攒起来之后汇总
- silent：只记录，不用提醒
- ignore：广告、灌水、重复无价值信息
只输出一个 JSON 对象，不要任何解释：{"route":"notify|digest|silent|ignore","urgency":0到1的小数,"reason":"不超过20字"}"""


@dataclass
class ChatResult:
    text: str
    prompt_tokens: int
    completion_tokens: int
    latency_ms: float
    model: str


class ChatClient(Protocol):
    name: str
    model: str

    def complete(
        self, messages: list[dict[str, str]], *, max_tokens: int = 160, temperature: float = 0.0
    ) -> ChatResult:  # pragma: no cover - Protocol
        ...


def build_router_messages(event: Event) -> list[dict[str, str]]:
    payload = {
        "source": event.source,
        "kind": event.kind,
        "ts": event.ts,
        "session_id": event.session_id,
        "priority_hint": event.priority_hint,
        "content": event.content,
    }
    return [
        {"role": "system", "content": ROUTER_SYSTEM_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def parse_router_output(text: str) -> tuple[str, float, str, bool]:
    """解析模型输出，返回 (route, urgency, reason, parse_ok)。"""
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.startswith("json"):
            raw = raw[4:].strip()
    s, e = raw.find("{"), raw.rfind("}")
    if s == -1 or e == -1 or e <= s:
        return "silent", 0.0, "无法解析输出，降级为 silent", False
    try:
        obj = json.loads(raw[s : e + 1])
    except json.JSONDecodeError:
        return "silent", 0.0, "JSON 解析失败，降级为 silent", False
    route = obj.get("route")
    if route not in ROUTES:
        return "silent", 0.0, f"route 非法: {route!r}", False
    try:
        urgency = float(obj.get("urgency", 0.0))
    except (TypeError, ValueError):
        urgency = 0.0
    urgency = max(0.0, min(1.0, urgency))
    return route, urgency, str(obj.get("reason", ""))[:60], True


class MockChatClient:
    """确定性 Mock 路由器：验证流水线用，不代表真实模型效果。

    支持两种 prompt：
    - 单事件路由（ROUTER_SYSTEM_PROMPT）：返回 {"route","urgency","reason"}
    - 批量路由（BATCH_SYSTEM_PROMPT，含「聚合路由器」）：返回 {"notify","digest","ignore","summary"}
    """

    name = "mock"
    model = "mock-router-v0"

    URGENT_WORDS = ("紧急", "报警", "宕机", "线上事故", "马上", "立刻", "磁盘", "起火", "超时", "事故")
    IGNORE_WORDS = ("广告", "优惠券", "拼单", "秒杀", "砍一刀", "退订", "Newsletter")
    DIGEST_WORDS = ("审批", "汇总", "周报", "发票", "报价", "会议", "提醒", "询价", "日历")
    BATCH_LINE_RE = re.compile(r"^\[([0-9,]+)\]\s+(\S+)\s+(.*)$")
    GROUP_SUFFIX_RE = re.compile(r"\s+×\d+$")
    QUOTED_RE = re.compile(r'[「『“"]([^」』”"]{1,12})[」』”"]')
    TIME_RANGE_RE = re.compile(r"(\d{1,2}:\d{2})\D+(\d{1,2}:\d{2})")

    def __init__(self, delay_s: float = 0.02) -> None:
        self.delay_s = delay_s

    def _route(self, content: str, hint: float) -> tuple[str, float, str]:
        if hint >= 0.8 or any(w in content for w in self.URGENT_WORDS):
            return "notify", 0.9, "命中紧急关键词或优先级提示"
        if any(w in content for w in self.IGNORE_WORDS):
            return "ignore", 0.05, "广告或推广类"
        if any(w in content for w in self.DIGEST_WORDS):
            return "digest", 0.35, "不紧急，可汇总"
        return "silent", 0.15, "一般信息，记录即可"

    def _single_decide(self, user: str) -> str:
        payload: dict[str, Any] = {}
        try:
            payload = json.loads(user)
        except json.JSONDecodeError:
            pass
        content = str(payload.get("content", ""))
        hint = float(payload.get("priority_hint", 0.0) or 0.0)
        route, urgency, reason = self._route(content, hint)
        return json.dumps({"route": route, "urgency": urgency, "reason": reason}, ensure_ascii=False)

    def _batch_decide(self, user: str) -> str:
        notify: list[int] = []
        digest: list[int] = []
        ignore: list[int] = []
        n = 0
        for line in user.splitlines():
            m = self.BATCH_LINE_RE.match(line.strip())
            if not m:
                continue
            idxs = [int(x) for x in m.group(1).split(",") if x.strip().isdigit()]
            content = self.GROUP_SUFFIX_RE.sub("", m.group(3))
            n += len(idxs)
            route, _, _ = self._route(content, 0.0)
            if route == "notify":
                notify.extend(idxs)
            elif route == "digest":
                digest.extend(idxs)
            elif route == "ignore":
                ignore.extend(idxs)
        summary = f"本批{n}条：{len(notify)}条需提醒，{len(digest)}条可汇总，其余一般信息"
        return json.dumps(
            {"notify": notify, "digest": digest, "ignore": ignore, "summary": summary}, ensure_ascii=False
        )

    def _chat_decide(self, user: str) -> str:
        """Mock 规则助手：从自然语言里提取少量确定性规则操作，用于测试/演示链路。"""
        text = user.strip()
        quoted = [q.strip() for q in self.QUOTED_RE.findall(text) if q.strip()]
        ops: list[dict] = []
        if "静默" in text or "免打扰" in text:
            m = self.TIME_RANGE_RE.search(text)
            if m:
                ops.append({"op": "set_quiet_hours", "start": m.group(1), "end": m.group(2)})
        if "紧急" in text and any(w in text for w in ("加", "追加", "加入")) and quoted:
            ops.append({"op": "add_urgent_keywords", "keywords": quoted})
        if "汇总" in text and "邮件" in text:
            ops.append({"op": "add_digest", "sources": ["mail"], "contains": []})
        elif any(w in text for w in ("忽略", "不用提醒", "别提醒", "别打扰")) and "静默" not in text:
            sources = ["mail"] if "邮件" in text else ["im"]
            words = quoted if quoted else [w for w in ("广告", "优惠券", "拼单", "秒杀", "砍一刀") if w in text]
            if words:
                ops.append({"op": "add_ignore", "sources": sources, "contains": words})
        reply = "好的，已按你说的调整。" if ops else "明白了，规则保持不变。"
        return json.dumps({"reply": reply, "ops": ops}, ensure_ascii=False)

    def complete(
        self, messages: list[dict[str, str]], *, max_tokens: int = 160, temperature: float = 0.0
    ) -> ChatResult:
        t0 = time.perf_counter()
        system = messages[0].get("content", "") if messages else ""
        user = messages[-1].get("content", "") if messages else ""
        if "规则助手" in system:
            text = self._chat_decide(user)
        elif "对这批事件分类" in system:
            text = self._batch_decide(user)
        else:
            text = self._single_decide(user)
        time.sleep(self.delay_s)  # 模拟一次本地小模型调用耗时
        prompt_text = "\n".join(m.get("content", "") for m in messages)
        return ChatResult(
            text=text,
            prompt_tokens=estimate_tokens(prompt_text),
            completion_tokens=estimate_tokens(text),
            latency_ms=(time.perf_counter() - t0) * 1000.0,
            model=self.model,
        )


class OpenAICompatClient:
    """OpenAI 兼容 /chat/completions（Ollama、llama.cpp、vLLM、云端 API 均可用）。"""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout: float = 120.0,
        name: str = "openai-compat",
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout = timeout
        self.name = name

    def complete(
        self, messages: list[dict[str, str]], *, max_tokens: int = 160, temperature: float = 0.0
    ) -> ChatResult:
        url = f"{self.base_url}/chat/completions"
        body = {
            "model": self.model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": False,
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        req = urllib.request.Request(
            url, data=json.dumps(body, ensure_ascii=False).encode("utf-8"), headers=headers, method="POST"
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
            raise RuntimeError(f"LLM 调用失败（{url}）: {e}") from e
        latency_ms = (time.perf_counter() - t0) * 1000.0
        message = (data.get("choices") or [{}])[0].get("message") or {}
        text = message.get("content") or ""
        usage = data.get("usage") or {}
        prompt_text = "\n".join(m.get("content", "") for m in messages)
        return ChatResult(
            text=text,
            prompt_tokens=int(usage.get("prompt_tokens") or estimate_tokens(prompt_text)),
            completion_tokens=int(usage.get("completion_tokens") or estimate_tokens(text)),
            latency_ms=latency_ms,
            model=str(data.get("model") or self.model),
        )


def create_client(mode: str = "mock") -> ChatClient:
    """mode: mock | openai。openai 模式从环境变量读取配置。"""
    mode = (mode or "mock").lower()
    if mode == "mock":
        return MockChatClient()
    if mode == "openai":
        base_url = os.environ.get("PA51_LLM_BASE_URL", "http://localhost:11434/v1")
        model = os.environ.get("PA51_LLM_MODEL", "qwen3:4b")
        api_key = os.environ.get("PA51_LLM_API_KEY", "")
        return OpenAICompatClient(base_url=base_url, model=model, api_key=api_key)
    raise ValueError(f"未知的 LLM 模式: {mode!r}（可选 mock | openai）")
