# -*- coding: utf-8 -*-
"""统一多云端大模型客户端：支持 Gemini 原生 REST 与 OpenAI 兼容协议（DeepSeek/通义/智谱/Ollama 等）。"""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Any

import httpx
from PIL import Image

from .db import db_session, get_setting

PROVIDER_PRESETS: dict[str, dict[str, str]] = {
    "gemini": {
        "label": "Google Gemini（推荐识图+表格）",
        "protocol": "gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "text_model": "gemini-2.5-flash",
        "vision_model": "gemini-2.5-flash",
    },
    "deepseek": {
        "label": "DeepSeek 深度求索",
        "protocol": "openai_compatible",
        "base_url": "https://api.deepseek.com/v1",
        "text_model": "deepseek-chat",
        "vision_model": "deepseek-chat",
    },
    "qwen": {
        "label": "阿里通义千问 DashScope",
        "protocol": "openai_compatible",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "text_model": "qwen-plus",
        "vision_model": "qwen-vl-max",
    },
    "zhipu": {
        "label": "智谱 GLM",
        "protocol": "openai_compatible",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "text_model": "glm-4-flash",
        "vision_model": "glm-4v-flash",
    },
    "openai": {
        "label": "OpenAI / 兼容中转站",
        "protocol": "openai_compatible",
        "base_url": "https://api.openai.com/v1",
        "text_model": "gpt-4o-mini",
        "vision_model": "gpt-4o-mini",
    },
    "ollama": {
        "label": "本地 Ollama（无需 API Key）",
        "protocol": "openai_compatible",
        "base_url": "http://127.0.0.1:11434/v1",
        "text_model": "qwen2.5:7b",
        "vision_model": "qwen2.5vl:7b",
    },
}


def get_llm_config() -> dict[str, str]:
    try:
        with db_session() as conn:
            return {
                "provider": get_setting(conn, "llm_provider", "gemini"),
                "protocol": get_setting(conn, "llm_protocol", "gemini"),
                "base_url": get_setting(
                    conn, "llm_base_url", "https://generativelanguage.googleapis.com/v1beta"
                ).rstrip("/"),
                "api_key": get_setting(conn, "llm_api_key", "").strip(),
                "text_model": get_setting(conn, "llm_text_model", "gemini-2.5-flash").strip(),
                "vision_model": get_setting(conn, "llm_vision_model", "gemini-2.5-flash").strip(),
            }
    except Exception:
        return {
            "provider": "gemini",
            "protocol": "gemini",
            "base_url": "https://generativelanguage.googleapis.com/v1beta",
            "api_key": "",
            "text_model": "gemini-2.5-flash",
            "vision_model": "gemini-2.5-flash",
        }


def is_llm_configured(cfg: dict[str, str] | None = None) -> bool:
    c = cfg or get_llm_config()
    if c["provider"] == "ollama":
        return bool(c["base_url"] and c["text_model"])
    return bool(c["api_key"] and c["base_url"] and c["text_model"])


def _encode_image_jpeg_b64(path: str | Path, max_side: int = 1600) -> tuple[str, str]:
    """将本地图片压缩缩放为 JPEG base64，控制传输体积并兼容常见格式。"""
    p = Path(path)
    with Image.open(p) as im:
        if im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        elif im.mode == "L":
            im = im.convert("RGB")
        w, h = im.size
        if max(w, h) > max_side:
            scale = max_side / float(max(w, h))
            im = im.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=82, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii"), "image/jpeg"


def _extract_json_block(text: str) -> Any:
    raw = text.strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        if len(lines) >= 3:
            raw = "\n".join(lines[1:-1]).strip()
            if raw.lower().startswith("json"):
                raw = raw[4:].strip()
    try:
        return json.loads(raw)
    except Exception:
        start = raw.find("{")
        end = raw.rfind("}")
        if start >= 0 and end > start:
            return json.loads(raw[start : end + 1])
        start_a = raw.find("[")
        end_a = raw.rfind("]")
        if start_a >= 0 and end_a > start_a:
            return json.loads(raw[start_a : end_a + 1])
        raise


def _call_gemini(
    cfg: dict[str, str],
    model: str,
    contents: list[dict[str, Any]],
    system_prompt: str = "",
    json_mode: bool = False,
    timeout: float = 60.0,
) -> str:
    url = f"{cfg['base_url']}/models/{model}:generateContent?key={cfg['api_key']}"
    body: dict[str, Any] = {"contents": contents}
    if system_prompt:
        body["systemInstruction"] = {"parts": [{"text": system_prompt}]}
    gen_cfg: dict[str, Any] = {"temperature": 0.2}
    if json_mode:
        gen_cfg["responseMimeType"] = "application/json"
    body["generationConfig"] = gen_cfg

    with httpx.Client(timeout=timeout) as client:
        resp = client.post(url, json=body)
    if resp.status_code >= 400:
        raise RuntimeError(f"Gemini API 错误 ({resp.status_code}): {resp.text[:400]}")
    data = resp.json()
    cands = data.get("candidates") or []
    if not cands:
        raise RuntimeError(f"Gemini 未返回候选内容: {str(data)[:300]}")
    parts = cands[0].get("content", {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts).strip()


def _call_openai_compat(
    cfg: dict[str, str],
    model: str,
    messages: list[dict[str, Any]],
    json_mode: bool = False,
    timeout: float = 60.0,
) -> str:
    url = f"{cfg['base_url']}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if cfg["api_key"]:
        headers["Authorization"] = f"Bearer {cfg['api_key']}"
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
    }
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    with httpx.Client(timeout=timeout) as client:
        resp = client.post(url, headers=headers, json=body)
        if resp.status_code == 400 and json_mode and "response_format" in resp.text:
            body.pop("response_format", None)
            resp = client.post(url, headers=headers, json=body)
    if resp.status_code >= 400:
        raise RuntimeError(f"LLM API 错误 ({resp.status_code}): {resp.text[:400]}")
    data = resp.json()
    choices = data.get("choices") or []
    if not choices:
        raise RuntimeError(f"LLM 未返回结果: {str(data)[:300]}")
    return (choices[0].get("message", {}).get("content") or "").strip()


def chat_text(
    messages: list[dict[str, str]],
    system_prompt: str = "",
    json_mode: bool = False,
    timeout: float = 60.0,
) -> str:
    cfg = get_llm_config()
    if not is_llm_configured(cfg):
        raise RuntimeError("尚未配置云端大模型 API Key")

    if cfg["protocol"] == "gemini":
        contents = []
        for m in messages:
            role = "model" if m["role"] == "assistant" else "user"
            contents.append({"role": role, "parts": [{"text": m["content"]}]})
        return _call_gemini(
            cfg, cfg["text_model"], contents, system_prompt=system_prompt, json_mode=json_mode, timeout=timeout
        )

    oai_msgs: list[dict[str, Any]] = []
    if system_prompt:
        oai_msgs.append({"role": "system", "content": system_prompt})
    oai_msgs.extend(messages)
    return _call_openai_compat(cfg, cfg["text_model"], oai_msgs, json_mode=json_mode, timeout=timeout)


def chat_vision(
    prompt: str,
    image_paths: list[str | Path],
    system_prompt: str = "",
    json_mode: bool = False,
    timeout: float = 90.0,
) -> str:
    cfg = get_llm_config()
    if not is_llm_configured(cfg):
        raise RuntimeError("尚未配置云端大模型 API Key")
    model = cfg["vision_model"] or cfg["text_model"]
    encoded: list[tuple[str, str]] = []
    for p in image_paths[:8]:
        path_obj = Path(p)
        if path_obj.exists():
            encoded.append(_encode_image_jpeg_b64(path_obj))

    if cfg["protocol"] == "gemini":
        parts: list[dict[str, Any]] = [{"text": prompt}]
        for b64, mime in encoded:
            parts.append({"inline_data": {"mime_type": mime, "data": b64}})
        contents = [{"role": "user", "parts": parts}]
        return _call_gemini(
            cfg, model, contents, system_prompt=system_prompt, json_mode=json_mode, timeout=timeout
        )

    content_parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for b64, mime in encoded:
        content_parts.append(
            {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}}
        )
    oai_msgs: list[dict[str, Any]] = []
    if system_prompt:
        oai_msgs.append({"role": "system", "content": system_prompt})
    oai_msgs.append({"role": "user", "content": content_parts})
    return _call_openai_compat(cfg, model, oai_msgs, json_mode=json_mode, timeout=timeout)


def chat_json(
    prompt: str,
    system_prompt: str = "",
    image_paths: list[str | Path] | None = None,
) -> Any:
    if image_paths:
        txt = chat_vision(prompt, image_paths, system_prompt=system_prompt, json_mode=True)
    else:
        txt = chat_text(
            [{"role": "user", "content": prompt}], system_prompt=system_prompt, json_mode=True
        )
    return _extract_json_block(txt)


def test_connection(override_cfg: dict[str, str] | None = None) -> dict[str, Any]:
    cfg = get_llm_config()
    if override_cfg:
        for k, v in override_cfg.items():
            if v is not None and (k != "api_key" or str(v).strip()):
                cfg[k] = str(v).strip().rstrip("/") if k == "base_url" else str(v).strip()
    if not is_llm_configured(cfg):
        return {"ok": False, "message": "请先填写 API Key（本地 Ollama 除外）和模型名称"}
    try:
        if cfg["protocol"] == "gemini":
            reply = _call_gemini(
                cfg,
                cfg["text_model"],
                [{"role": "user", "parts": [{"text": "请回复OK"}]}],
                timeout=25.0,
            )
        else:
            reply = _call_openai_compat(
                cfg,
                cfg["text_model"],
                [{"role": "user", "content": "请回复OK"}],
                timeout=25.0,
            )
        return {
            "ok": True,
            "message": f"连接成功！模型 {cfg['text_model']} 返回：{reply[:60]}",
        }
    except Exception as exc:
        return {"ok": False, "message": f"连接失败：{exc}"}
