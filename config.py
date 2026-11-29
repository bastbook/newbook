"""配置读写与校验。"""
from __future__ import annotations
import json
import os
import re
from pathlib import Path

APP_NAME = "bledoor"

DEFAULT_CONFIG: dict = {
    "device_name": "",
    "device_address": "",
    "service_uuid": "",
    "write_uuid": "",
    "payload_hex": "",
    "payload_text": "",
    "write_with_response": False,
    "connect_timeout": 12.0,
    "scan_timeout": 8.0,
    "write_timeout": 4.0,
    "open_delay": 0.2,
    "auto_disconnect": True,
}

class ConfigError(Exception):
    """配置格式错误（可直接展示给用户）。"""

def config_path() -> Path:
    env = os.environ.get("BLEDOOR_HOME")
    if env:
        return Path(env).expanduser() / "config.json"
    android = os.environ.get("ANDROID_PRIVATE")
    if android:
        return Path(android) / "config.json"
    home = Path.home() / f".{APP_NAME}"
    try:
        home.mkdir(parents=True, exist_ok=True)
        probe = home / ".w"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return home / "config.json"
    except OSError:
        fallback = Path(__file__).resolve().parents[1] / "user_data"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback / "config.json"

def load(path: Path | None = None) -> dict:
    path = path or config_path()
    cfg = dict(DEFAULT_CONFIG)
    if not path.exists():
        return cfg
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        try:
            path.replace(path.with_suffix(".bad"))
        except OSError:
            pass
        return cfg
    if isinstance(data, dict):
        for key in DEFAULT_CONFIG:
            if key in data and data[key] is not None:
                cfg[key] = data[key]
    return cfg

def save(cfg: dict, path: Path | None = None) -> Path:
    path = path or config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    clean = {key: cfg.get(key, DEFAULT_CONFIG[key]) for key in DEFAULT_CONFIG}
    tmp = path.with_name(path.name + ".tmp")
    try:
        tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return path

_HEX = re.compile(r"^[0-9a-fA-F]+$")
_UUID_FULL = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_MAC = re.compile(r"^([0-9a-fA-F]{2}[:-]){5}[0-9a-fA-F]{2}$")
BASE_UUID_SUFFIX = "-0000-1000-8000-00805f9b34fb"

def normalize_uuid(value: str) -> str:
    raw = (value or "").strip().lower()
    if not raw:
        return ""
    if raw.startswith("0x"):
        raw = raw[2:]
    compact = re.sub(r"[\s\-]", "", raw)
    if _HEX.match(compact):
        if len(compact) == 4:
            return f"0000{compact}{BASE_UUID_SUFFIX}"
        if len(compact) == 8:
            return f"{compact}{BASE_UUID_SUFFIX}"
        if len(compact) == 32:
            return f"{compact[:8]}-{compact[8:12]}-{compact[12:16]}-{compact[16:20]}-{compact[20:]}"
    if _UUID_FULL.match(raw):
        return raw
    raise ConfigError(f"UUID 格式不对：{value!r}")

def normalize_mac(value: str) -> str:
    raw = (value or "").strip().upper().replace("-", ":")
    if not raw:
        return ""
    if not _MAC.match(raw):
        raise ConfigError(f"MAC 地址格式不对：{value!r}")
    return raw

def parse_payload(cfg: dict) -> bytes:
    hex_str = str(cfg.get("payload_hex") or "").strip()
    if hex_str:
        compact = re.sub(r"[\s,;:\-]", "", hex_str)
        if compact.lower().startswith("0x"):
            compact = compact[2:]
        if not compact or not _HEX.match(compact):
            raise ConfigError("指令只能是 0-9 / A-F，或留空改用文本指令")
        if len(compact) % 2:
            raise ConfigError("十六进制指令必须是偶数位")
        return bytes.fromhex(compact)
    text = str(cfg.get("payload_text") or "")
    if text:
        return text.encode("utf-8")
    raise ConfigError("还没设置开门指令：请填十六进制指令或文本指令")

def validate(cfg: dict, require_target: bool = True, require_command: bool = True) -> dict:
    out = dict(cfg)
    out["device_name"] = str(cfg.get("device_name") or "").strip()
    out["device_address"] = normalize_mac(str(cfg.get("device_address") or ""))
    out["service_uuid"] = normalize_uuid(str(cfg.get("service_uuid") or ""))
    out["write_uuid"] = normalize_uuid(str(cfg.get("write_uuid") or ""))

    if require_target and not (out["device_name"] or out["device_address"]):
        raise ConfigError("还没设置门禁设备：填 MAC 地址，或填设备名后先扫描一次")
    if require_command and not out["write_uuid"]:
        raise ConfigError("还没设置写入特征值 UUID")

    out["write_with_response"] = bool(cfg.get("write_with_response", False))
    out["auto_disconnect"] = bool(cfg.get("auto_disconnect", True))
    for key, low, high in (
        ("connect_timeout", 3.0, 60.0),
        ("scan_timeout", 2.0, 60.0),
        ("write_timeout", 1.0, 30.0),
        ("open_delay", 0.0, 5.0),
    ):
        try:
            value = float(cfg.get(key, DEFAULT_CONFIG[key]))
        except (TypeError, ValueError):
            raise ConfigError(f"{key} 必须是数字") from None
        out[key] = min(max(value, low), high)

    out["payload_hex"] = str(cfg.get("payload_hex") or "").strip()
    out["payload_text"] = str(cfg.get("payload_text") or "")
    if require_command:
        parse_payload(out)
    return out

def describe(cfg: dict) -> str:
    target = cfg.get("device_address") or cfg.get("device_name") or "未设置设备"
    uuid = cfg.get("write_uuid") or "未设置特征值"
    if len(uuid) > 8:
        uuid = uuid[:8] + "…"
    return f"{target} · {uuid}"