"""Inbound QQ voice/video/file attachments: validate, download to disk, describe local paths."""
from __future__ import annotations

import asyncio
import ipaddress
import mimetypes
import os
import re
import socket
import time
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urljoin, urlparse

import aiohttp

MEDIA_KINDS = {"voice", "video", "file"}


def classify_attachment(attachment: Dict[str, Any]) -> str:
    raw = str(attachment.get("content_type") or "").split(";", 1)[0].strip().lower()
    if raw.startswith("image"):
        return "image"
    if raw in {"voice", "audio"} or raw.startswith("audio/"):
        return "voice"
    if raw.startswith("video/"):
        return "video"
    if raw == "file":
        return "file"
    # Some QQ events omit content_type on images. Preserve the legacy image path.
    return "image" if raw == "" else "file"


def _safe_name(attachment: Dict[str, Any], kind: str, url: str) -> str:
    declared = str(attachment.get("filename") or attachment.get("file_name") or "")
    if not declared:
        declared = unquote(urlparse(url).path.rsplit("/", 1)[-1])
    name = unicodedata.normalize("NFC", declared).replace("\x00", "")
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", name).strip(" .")
    if len(name) > 96:
        stem, ext = os.path.splitext(name)
        name = stem[: 96 - len(ext)] + ext[:16]
    if not name:
        name = f"{kind}.bin"
    if "." not in name:
        fallback = {"voice": ".wav", "video": ".mp4"}.get(kind)
        if fallback:
            name += fallback
    return name


def _normalize_ips(addresses: List[Tuple[Any, ...]]) -> List[ipaddress._BaseAddress]:
    result: List[ipaddress._BaseAddress] = []
    for row in addresses:
        try:
            ip = ipaddress.ip_address(str(row[4][0]).split("%", 1)[0])
        except ValueError:
            continue
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        result.append(ip)
    return result


def is_public_ip(value: str) -> bool:
    try:
        ip: ipaddress._BaseAddress = ipaddress.ip_address(value.split("%", 1)[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
            ip = ip.ipv4_mapped
        return ip.is_global
    except ValueError:
        return False


def validate_url_syntax(url: str, *, allow_loopback: bool = False) -> Tuple[bool, str]:
    try:
        parsed = urlparse(str(url or "").strip())
    except ValueError:
        return False, "URL 无效"
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False, "只支持 HTTP(S) 附件链接"
    if parsed.username or parsed.password:
        return False, "附件 URL 不应带凭据"
    host = parsed.hostname.lower()
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".localhost"):
        if allow_loopback:
            return True, ""
        return False, "拒绝访问本机地址"
    try:
        literal = ipaddress.ip_address(host.split("%", 1)[0])
    except ValueError:
        literal = None
    if literal is not None:
        if isinstance(literal, ipaddress.IPv6Address) and literal.ipv4_mapped is not None:
            literal = literal.ipv4_mapped
        if allow_loopback and literal.is_loopback:
            return True, ""
        if not literal.is_global:
            return False, "拒绝访问内网/保留地址"
        return True, "仅允许公网 IP"
    return True, "仅允许公网域名"


async def validate_download_url(url: str, *, allow_loopback: bool = False) -> Tuple[bool, str]:
    ok, reason = validate_url_syntax(url, allow_loopback=allow_loopback)
    if not ok:
        return False, reason
    parsed = urlparse(url)
    host = parsed.hostname or ""
    try:
        infos = await asyncio.to_thread(
            socket.getaddrinfo, host, parsed.port or (443 if parsed.scheme == "https" else 80),
            type=socket.SOCK_STREAM,
        )
    except OSError:
        return False, "无法解析附件域名"
    ips = _normalize_ips(infos)
    if not ips:
        return False, "附件域名没有可用地址"
    for ip in ips:
        if ip.is_loopback and allow_loopback:
            continue
        if not ip.is_global:
            return False, "拒绝下载到内网/保留地址"
    return True, ""


async def download_attachment(
    url: str,
    *,
    kind: str,
    filename: str,
    declared_type: str,
    max_bytes: int,
    dest_dir: str,
    allow_loopback: bool = False,
) -> Dict[str, Any]:
    """Download one QQ attachment; return metadata or raise ValueError with a user-safe reason.

    allow_loopback exists only for local deterministic tests; production callers leave it false.
    """
    if kind not in MEDIA_KINDS:
        raise ValueError(f"不支持的附件类型：{kind}")
    if max_bytes <= 0:
        raise ValueError("附件大小上限配置无效")
    original = str(url or "").strip()
    if not original:
        raise ValueError("平台没有提供下载链接")
    current = original
    timeout = aiohttp.ClientTimeout(total=120, sock_read=45)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for _hop in range(4):
            ok, reason = await validate_download_url(current, allow_loopback=allow_loopback)
            if not ok:
                raise ValueError(reason)
            async with session.get(current, allow_redirects=False, headers={"Accept": "*/*"}) as response:
                if response.status in {301, 302, 303, 307, 308}:
                    location = response.headers.get("location", "")
                    if not location:
                        raise ValueError(f"下载重定向缺少地址（HTTP {response.status}）")
                    current = urljoin(current, location)
                    continue
                if response.status != 200:
                    raise ValueError(f"下载失败（HTTP {response.status}）")
                content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower() or declared_type or "application/octet-stream"
                length = response.content_length
                if length is not None and length > max_bytes:
                    raise ValueError(f"文件太大（{length} 字节，上限 {max_bytes} 字节）")
                chunks: List[bytes] = []
                total = 0
                async for chunk in response.content.iter_chunked(64 * 1024):
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(f"文件传输超过大小上限 {max_bytes} 字节，已中止")
                    chunks.append(chunk)
                raw = b"".join(chunks)
                directory = Path(dest_dir)
                directory.mkdir(parents=True, exist_ok=True)
                final_name = f"{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:6]}-{filename}"
                target = directory / final_name
                temporary = directory / f".{final_name}.part"
                temporary.write_bytes(raw)
                os.replace(temporary, target)
                return {
                    "kind": kind,
                    "path": str(target.resolve()),
                    "name": filename,
                    "content_type": content_type,
                    "size": len(raw),
                }
    raise ValueError("附件重定向次数过多")


def attachment_descriptions(notes: List[Dict[str, Any]]) -> str:
    """Render downloaded attachments as plain prompt context the model can read."""
    if not notes:
        return ""
    labels = {"voice": "语音", "video": "视频", "file": "文件"}
    lines: List[str] = []
    for note in notes:
        kind = str(note.get("kind") or "file")
        label = labels.get(kind, "附件")
        if note.get("error"):
            lines.append(f"【{label}附件未能取得】{note.get('name') or ''}：{note['error']}".rstrip("："))
            continue
        lines.append(f"【对方发来{label}】{note.get('name', '')}")
        lines.append(f"- 本地路径：{note['path']}")
        lines.append(f"- 类型：{note.get('content_type') or '未知'}；大小：{note.get('size', 0)} 字节")
        asr = str(note.get("asr_text") or "").strip()
        if asr:
            lines.append(f"- 语音转写：{asr}")
        elif kind == "voice":
            lines.append("- 语音转写：平台未提供，请用可用工具读取本地音频文件。")
    return "\n".join(lines)


def prepare_notes(attachments: List[Dict[str, Any]]) -> List[Tuple[str, str, str, str]]:
    """Return (kind, url, safe filename, declared type) for non-image attachments in order."""
    plans: List[Tuple[str, str, str, str]] = []
    for attachment in list(attachments or [])[:10]:
        kind = classify_attachment(attachment)
        if kind == "image":
            continue
        declared = str(attachment.get("content_type") or "").split(";", 1)[0].strip().lower()
        # QQ voice messages may offer a PCM/WAV rendition; it is easier for local tools to read.
        url = str((attachment.get("voice_wav_url") if kind == "voice" else "") or attachment.get("url") or "")
        plans.append((kind, url, _safe_name(attachment, kind, url), declared))
    return plans
