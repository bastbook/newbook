"""开门业务流程（真实蓝牙版：基于 Bleak）。"""
from __future__ import annotations
import asyncio
import threading
import time
from typing import Callable
import config as config_mod

# 尝试导入真实的蓝牙库
try:
    from bleak import BleakClient, BleakScanner
    from bleak.exc import BleakError as NativeBleakError
except ImportError:
    raise ImportError("请先在终端运行: pip install bleak")

class BleError(Exception):
    def __init__(self, stage, message, hint=""):
        super().__init__(message)
        self.stage = stage
        self.message = message
        self.hint = hint

class DoorError(Exception):
    def __init__(self, stage: str, message: str, hint: str = ""):
        super().__init__(message)
        self.stage = stage
        self.message = message
        self.hint = hint
    def __str__(self) -> str:
        return f"【{self.stage}】{self.message}" + (f"\n{self.hint}" if self.hint else "")

# ---------------- 异步事件循环管理器 ----------------
# 因为 Kivy 在主线程运行，而 Bleak 是异步的，我们需要在后台开一个专用的事件循环来跑蓝牙任务
class AsyncRunner:
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        self.thread.start()

    def _run_loop(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def run(self, coro):
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        return future.result()

_runner = AsyncRunner()

# ---------------- 真实蓝牙模块封装 ----------------
class RealTransport:
    name = "真实蓝牙(Bleak)"

    def __init__(self):
        self.client = None
        self.connected = False

    def ensure_ready(self):
        pass

    def scan(self, timeout: float):
        async def _scan():
            try:
                # return_adv=True 可以获取到包含名字的更详细信息
                devices = await BleakScanner.discover(timeout=timeout, return_adv=True)
                return [d[0] for d in devices.values()]
            except Exception as e:
                raise BleError("扫描", f"扫描出错: {e}")
        try:
            return _runner.run(_scan())
        except NativeBleakError as e:
            raise BleError("扫描", str(e))

    def connect(self, target: str, timeout: float):
        async def _connect():
            try:
                self.client = BleakClient(target, timeout=timeout)
                await self.client.connect()
                self.connected = True
            except Exception as e:
                self.connected = False
                raise e
        try:
            _runner.run(_connect())
        except Exception as e:
            raise BleError("连接", f"连接失败: {e}", "确保设备已开启且在范围内")

    def disconnect(self):
        async def _disconnect():
            if self.client and self.client.is_connected:
                await self.client.disconnect()
            self.connected = False
        try:
            _runner.run(_disconnect())
        except Exception:
            pass

    def services(self) -> dict:
        async def _services():
            mapping = {}
            for service in self.client.services:
                chars = [str(c.uuid) for c in service.characteristics]
                mapping[str(service.uuid)] = chars
            return mapping
        try:
            return _runner.run(_services())
        except Exception as e:
            raise BleError("服务", f"获取服务失败: {e}")

    def write(self, uuid: str, data: bytes, with_response: bool, timeout: float):
        async def _write():
            await self.client.write_gatt_char(uuid, data, response=with_response)
        try:
            _runner.run(_write())
        except Exception as e:
            raise BleError("写入", f"写入指令失败: {e}", "请检查 写入特征值 UUID 是否正确")

    def close(self):
        self.disconnect()

def create_transport():
    return RealTransport()

# ---------------- 核心开门逻辑 ----------------
class DoorOpener:
    def __init__(self, transport, settings, logger=None):
        self.transport = transport
        self.settings = settings
        self._log = logger if logger else (lambda msg: None)
        self._lock = threading.Lock()
        self._target = None

    def _target_of(self, cfg: dict) -> str:
        return cfg["device_address"] or cfg["device_name"]

    def _connect_with_retry(self, target: str, timeout: float) -> None:
        last = None
        for attempt in (1, 2):
            try:
                self._log(f"连接 {target}（第 {attempt} 次）")
                self.transport.connect(target, timeout)
                self._target = target
                return
            except Exception as exc:
                last = exc
                self._log(f"连接失败：{exc}")
                if attempt == 1:
                    self._safe_disconnect()
                    time.sleep(0.8)
        if last: raise last

    def _safe_disconnect(self) -> None:
        self._target = None
        try:
            self.transport.disconnect()
        except Exception:
            pass

    def open(self) -> dict:
        if not self._lock.acquire(blocking=False):
            raise DoorError("忙", "上一次开门还没结束", "等一两秒再点")
        started = time.monotonic()
        stage = "准备"
        try:
            cfg = config_mod.validate(self.settings)
            data = config_mod.parse_payload(cfg)
            target = self._target_of(cfg)
            self._log(f"目标 {target}，指令 {data.hex(' ')}")

            self.transport.ensure_ready()
            stage = "连接"
            self._connect_with_retry(target, cfg["connect_timeout"])

            stage = "服务"
            mapping = self.transport.services()
            self._log("发现服务")

            stage = "写入"
            self.transport.write(cfg["write_uuid"], data, cfg["write_with_response"], cfg["write_timeout"])
            self._log("指令已写入")

            if cfg["open_delay"] > 0:
                time.sleep(cfg["open_delay"])
            if cfg["auto_disconnect"]:
                stage = "断开"
                self._safe_disconnect()

            elapsed = int((time.monotonic() - started) * 1000)
            self._log(f"开门流程完成（{elapsed} ms）")
            return {"ok": True, "elapsed_ms": elapsed}
        except BleError as exc:
            self._safe_disconnect()
            raise DoorError(exc.stage or stage, exc.message, exc.hint) from exc
        except config_mod.ConfigError as exc:
            raise DoorError("配置", str(exc), "到设置页补全配置") from exc
        except Exception as exc:
            self._safe_disconnect()
            raise DoorError(stage, str(exc), "重试一次；仍失败请到日志页看详细记录")
        finally:
            self._lock.release()

    def probe(self) -> dict:
        if not self._lock.acquire(blocking=False):
            raise DoorError("忙", "上一次操作还没结束", "")
        try:
            cfg = config_mod.validate(self.settings, require_target=True, require_command=False)
            self.transport.ensure_ready()
            self._connect_with_retry(self._target_of(cfg), cfg["connect_timeout"])
            mapping = self.transport.services()
            self._safe_disconnect()
            return mapping
        finally:
            self._lock.release()

    def close(self) -> None:
        with self._lock:
            self.transport.close()