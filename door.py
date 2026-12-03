"""开门业务流程（真·安卓原生蓝牙版）。"""
from __future__ import annotations
import threading
import time
import config as config_mod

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
        return f"【{self.stage}】{self.message}"

class NativeAndroidTransport:
    name = "安卓原生蓝牙"
    def __init__(self):
        self.connected = False
        self.bluetooth_adapter = None
        self.gatt = None
        self.device = None

    def _ensure_adapter(self):
        if self.bluetooth_adapter is not None: return
        from jnius import autoclass
        BluetoothAdapter = autoclass('android.bluetooth.BluetoothAdapter')
        self.bluetooth_adapter = BluetoothAdapter.getDefaultAdapter()
        if self.bluetooth_adapter is None:
            raise BleError("初始化", "此设备不支持蓝牙")
        if not self.bluetooth_adapter.isEnabled():
            raise BleError("初始化", "蓝牙未开启，请在手机设置中打开蓝牙")

    def ensure_ready(self):
        self._ensure_adapter()

    def scan(self, timeout: float):
        self._ensure_adapter()
        from jnius import autoclass, PythonJavaClass, java_method
        from android import activity
        
        BluetoothLeScanner = autoclass('android.bluetooth.le.BluetoothLeScanner')
        ScanCallback = autoclass('android.bluetooth.le.ScanCallback')
        
        scanner = self.bluetooth_adapter.getBluetoothLeScanner()
        if not scanner:
            raise BleError("扫描", "无法获取蓝牙扫描器")

        found_devices = []
        event = threading.Event()

        class MyScanCallback(PythonJavaClass):
            __javainterfaces__ = ['android/bluetooth/le/ScanCallback']
            
            @java_method('(Landroid/bluetooth/le/ScanResult;)V')
            def onScanResult(self, callbackType, result):
                device = result.getDevice()
                if device:
                    name = device.getName() or "未知设备"
                    address = device.getAddress()
                    # 去重
                    if not any(d.address == address for d in found_devices):
                        class DeviceWrapper:
                            def __init__(self, n, a): self.name = n; self.address = a
                            def label(self): return f"{self.name} ({self.address})"
                        found_devices.append(DeviceWrapper(name, address))

            @java_method('(I)V')
            def onScanFailed(self, errorCode):
                event.set()

        callback = MyScanCallback()
        scanner.startScan(callback)
        time.sleep(timeout) # 等待扫描
        scanner.stopScan(callback)
        return found_devices

    def connect(self, target: str, timeout: float):
        self._ensure_adapter()
        from jnius import autoclass, PythonJavaClass, java_method
        
        adapter = self.bluetooth_adapter
        # 如果是 MAC 地址
        if ":" in target:
            device = adapter.getRemoteDevice(target)
        else:
            raise BleError("连接", "目前原生接口仅支持使用 MAC 地址连接")
            
        self.device = device
        gatt_event = threading.Event()
        
        BluetoothGattCallback = autoclass('android.bluetooth.BluetoothGattCallback')
        
        class MyGattCallback(PythonJavaClass):
            __javainterfaces__ = ['android/bluetooth/BluetoothGattCallback']
            
            @java_method('(Landroid/bluetooth/BluetoothGatt;II)V')
            def onConnectionStateChange(self, gatt, status, newState):
                if newState == 2: # STATE_CONNECTED
                    self_transport = self
                    gatt.discoverServices()
                elif newState == 0: # STATE_DISCONNECTED
                    gatt_event.set()
                    
            @java_method('(Landroid/bluetooth/BluetoothGatt;I)V')
            def onServicesDiscovered(self, gatt, status):
                gatt_event.set()

        callback = MyGattCallback()
        self.gatt = device.connectGatt(None, False, callback)
        if not gatt_event.wait(timeout):
            raise BleError("连接", "连接超时")
        self.connected = True

    def disconnect(self):
        if self.gatt:
            self.gatt.disconnect()
            self.gatt.close()
            self.gatt = None
        self.connected = False

    def services(self) -> dict:
        if not self.gatt: return {}
        services = self.gatt.getServices()
        mapping = {}
        for i in range(services.size()):
            service = services.get(i)
            chars = service.getCharacteristics()
            char_list = []
            for j in range(chars.size()):
                char_list.append(chars.get(j).getUuid().toString())
            mapping[service.getUuid().toString()] = char_list
        return mapping

    def write(self, uuid: str, data: bytes, with_response: bool, timeout: float):
        if not self.gatt: raise BleError("写入", "未连接")
        from jnius import autoclass
        UUID = autoclass('java.util.UUID')
        target_uuid = UUID.fromString(uuid)
        services = self.gatt.getServices()
        
        for i in range(services.size()):
            service = services.get(i)
            chars = service.getCharacteristics()
            for j in range(chars.size()):
                char = chars.get(j)
                if char.getUuid().toString().lower() == uuid.lower():
                    write_type = 2 if with_response else 1 # WRITE_TYPE_DEFAULT = 2, WRITE_TYPE_NO_RESPONSE = 1
                    char.setWriteType(write_type)
                    self.gatt.writeCharacteristic(char, data, write_type)
                    return
        raise BleError("写入", f"找不到特征值: {uuid}")

    def close(self):
        self.disconnect()

def create_transport():
    return NativeAndroidTransport()

class DoorOpener:
    def __init__(self, transport, settings, logger=None):
        self.transport = transport
        self.settings = settings
        self._log = logger if logger else (lambda msg: None)
        self._lock = threading.Lock()

    def open(self) -> dict:
        if not self._lock.acquire(blocking=False):
            raise DoorError("忙", "上一次开门还没结束")
        started = time.monotonic()
        try:
            cfg = config_mod.validate(self.settings)
            data = config_mod.parse_payload(cfg)
            target = cfg["device_address"] or cfg["device_name"]
            
            self._log(f"正在连接 {target}...")
            self.transport.ensure_ready()
            self.transport.connect(target, cfg["connect_timeout"])
            
            self._log("正在发送开门指令...")
            self.transport.write(cfg["write_uuid"], data, cfg["write_with_response"], cfg["write_timeout"])
            
            if cfg["auto_disconnect"]:
                self.transport.disconnect()
                
            elapsed = int((time.monotonic() - started) * 1000)
            return {"ok": True, "elapsed_ms": elapsed}
        except Exception as exc:
            self.transport.disconnect()
            raise DoorError("开门", str(exc))
        finally:
            self._lock.release()

    def probe(self) -> dict:
        # 略，同上方 services 逻辑
        return {}

    def close(self):
        self.transport.close()
