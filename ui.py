"""简易 UI（Kivy）：一个大按钮开门 + 设置 / 扫描 / 日志三个页面。"""
from __future__ import annotations
import threading
import time
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from kivy.app import App
from kivy.clock import Clock
from kivy.core.text import LabelBase
from kivy.core.window import Window
from kivy.graphics import Color, Rectangle, RoundedRectangle
from kivy.metrics import dp, sp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.screenmanager import Screen, ScreenManager, SlideTransition
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput

from config import ConfigError, describe, load, parse_payload, save, validate
from door import DoorError, DoorOpener, BleError, create_transport

BG = (0.957, 0.965, 0.976, 1)
PANEL = (1.0, 1.0, 1.0, 1)
INK = (0.106, 0.141, 0.188, 1)
MUTED = (0.42, 0.447, 0.502, 1)
LINE = (0.886, 0.902, 0.933, 1)
ACCENT = (0.184, 0.427, 0.965, 1)
OK = (0.082, 0.502, 0.239, 1)
BAD = (0.788, 0.098, 0.098, 1)

KIND = {
    "primary": (ACCENT, (1, 1, 1, 1)),
    "ghost": (PANEL, INK),
    "danger": (PANEL, BAD),
}

FONT = "Roboto"
FONT_CANDIDATES = (
    "/system/fonts/NotoSansCJK-Regular.ttc",
    "/system/fonts/NotoSansSC-Regular.otf",
    "/system/fonts/DroidSansFallback.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/simhei.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
)

def register_cjk_font() -> str:
    for candidate in FONT_CANDIDATES:
        path = Path(candidate)
        if not path.exists():
            continue
        try:
            LabelBase.register(name="CJK", fn_regular=str(path))
            return "CJK"
        except Exception:
            continue
    return "Roboto"

class Box(BoxLayout):
    def __init__(self, bg=BG, radius=0, **kw):
        super().__init__(**kw)
        with self.canvas.before:
            self._color = Color(*bg)
            if radius:
                self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(radius)])
            else:
                self._rect = Rectangle(pos=self.pos, size=self.size)
        self.bind(pos=self._sync, size=self._sync)

    def _sync(self, *_):
        self._rect.pos = self.pos
        self._rect.size = self.size

    def set_bg(self, rgba):
        self._color.rgba = rgba

def text_label(text="", size=12, bold=False, color=INK, halign="left", wrap=True, **kw) -> Label:
    lbl = Label(
        text=text,
        font_name=FONT,
        font_size=sp(size),
        bold=bold,
        color=color,
        halign=halign,
        valign="middle",
        size_hint_y=None,
        **kw,
    )
    if wrap:
        lbl.bind(width=lambda inst, w: setattr(inst, "text_size", (w, None)))
        lbl.bind(texture_size=lambda inst, ts: setattr(inst, "height", ts[1] + dp(2)))
        Clock.schedule_once(lambda _dt: setattr(lbl, "text_size", (lbl.width, None)), 0)
    else:
        lbl.height = dp(size + 8)
    return lbl

def action_button(text, on_release, kind="primary", height=48, **kw) -> Button:
    bg, fg = KIND[kind]
    kw.setdefault("size_hint_y", None)
    kw.setdefault("height", dp(height))
    btn = Button(
        text=text,
        font_name=FONT,
        font_size=sp(15),
        bold=True,
        color=fg,
        background_normal="",
        background_down="",
        background_color=bg,
        **kw,
    )
    btn.bind(on_release=lambda *_: on_release())
    return btn

def field(label_text: str, value: str, hint: str = "", numeric: bool = False) -> tuple:
    box = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(66), spacing=dp(2))
    box.add_widget(text_label(label_text, 11, False, MUTED))
    ti = TextInput(
        text=value,
        multiline=False,
        font_name=FONT,
        font_size=sp(14),
        size_hint_y=None,
        height=dp(40),
        padding=[dp(10), dp(11)],
        input_filter="float" if numeric else None,
    )
    box.add_widget(ti)
    if hint:
        ti.hint_text = hint
    return box, ti

class MainScreen(Screen):
    def __init__(self, app: "DoorApp", **kw):
        super().__init__(**kw)
        self.app = app
        root = Box(bg=BG, orientation="vertical", padding=[dp(20), dp(18)], spacing=dp(10))

        root.add_widget(text_label("蓝牙门禁", 22, True, INK))
        self.status = text_label("就绪", 15, True, MUTED)
        root.add_widget(self.status)
        self.detail = text_label("", 10, False, MUTED)
        root.add_widget(self.detail)

        self.open_btn = action_button("开 门", app.open_door, "primary", size_hint_y=1)
        root.add_widget(self.open_btn)

        grid = GridLayout(cols=2, spacing=dp(8), size_hint_y=None, height=dp(110))
        grid.add_widget(action_button("设置", app.go_settings, "ghost", height=50))
        grid.add_widget(action_button("扫描设备", app.go_scan, "ghost", height=50))
        grid.add_widget(action_button("查看服务", app.probe_services, "ghost", height=50))
        grid.add_widget(action_button("日志", app.go_log, "ghost", height=50))
        root.add_widget(grid)

        self.add_widget(root)

    def refresh(self) -> None:
        self.detail.text = describe(self.app.settings)

class SettingsScreen(Screen):
    def __init__(self, app: "DoorApp", **kw):
        super().__init__(**kw)
        self.app = app
        root = Box(bg=BG, orientation="vertical", padding=[dp(16), dp(12)], spacing=dp(8))

        header = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(8))
        header.add_widget(text_label("设置", 18, True, INK))
        header.add_widget(action_button("返回", app.go_home, "ghost", height=38, size_hint_x=None, width=dp(72)))
        root.add_widget(header)

        scroll = ScrollView(size_hint=(1, 1))
        form = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(4), padding=[0, dp(4)])
        form.bind(minimum_height=form.setter("height"))

        cfg = app.settings
        self.inputs = {}

        specs = (
            ("device_address", "门禁 MAC 地址", "AA:BB:CC:DD:EE:FF"),
            ("device_name", "或设备广播名", "DoorLock"),
            ("service_uuid", "服务 UUID（可留空）", "0000ffe0-…"),
            ("write_uuid", "写入特征值 UUID（必填）", "0000ffe1-…"),
            ("payload_hex", "开门指令（十六进制）", "a50101"),
        )
        for key, label, hint in specs:
            box, ti = field(label, str(cfg.get(key, "")), hint)
            self.inputs[key] = ti
            form.add_widget(box)

        box, ti = field("或文本指令", str(cfg.get("payload_text", "")), "OPEN")
        self.inputs["payload_text"] = ti
        form.add_widget(box)

        for key, label, hint in (
            ("connect_timeout", "连接超时（秒）", "12"),
            ("write_timeout", "写入超时（秒）", "4"),
            ("scan_timeout", "扫描时长（秒）", "8"),
            ("open_delay", "写入后等待（秒）", "0.2"),
        ):
            box, ti = field(label, str(cfg.get(key, "")), hint, numeric=True)
            self.inputs[key] = ti
            form.add_widget(box)

        self.response_btn = action_button(
            self._response_text(cfg.get("write_with_response", False)),
            self.toggle_response,
            "ghost",
            height=44,
        )
        form.add_widget(self.response_btn)

        form.add_widget(action_button("保存", self.save, "primary", height=50))
        scroll.add_widget(form)
        root.add_widget(scroll)

        self.hint_label = text_label("", 10, False, MUTED)
        root.add_widget(self.hint_label)
        self.add_widget(root)

    @staticmethod
    def _response_text(with_response: bool) -> str:
        return "写入方式：等待回执" if with_response else "写入方式：无回执"

    def refresh(self) -> None:
        cfg = self.app.settings
        for key, widget in self.inputs.items():
            widget.text = str(cfg.get(key, ""))
        self.response_btn.text = self._response_text(cfg.get("write_with_response", False))
        self.hint_label.text = ""

    def toggle_response(self) -> None:
        self.app.settings["write_with_response"] = not self.app.settings.get("write_with_response", False)
        self.response_btn.text = self._response_text(self.app.settings["write_with_response"])

    def save(self) -> None:
        cfg = dict(self.app.settings)
        for key, widget in self.inputs.items():
            cfg[key] = widget.text.strip()
        try:
            cfg = validate(cfg, require_target=False, require_command=False)
            if cfg.get("payload_hex") or cfg.get("payload_text"):
                parse_payload(cfg)
        except ConfigError as exc:
            self.hint_label.text = str(exc)
            self.hint_label.color = BAD
            return
        self.app.settings.update(cfg)
        path = save(self.app.settings)
        self.app.log(f"配置已保存到 {path}")
        self.hint_label.color = OK
        self.hint_label.text = "已保存"
        self.app.go_home()

class ScanScreen(Screen):
    def __init__(self, app: "DoorApp", **kw):
        super().__init__(**kw)
        self.app = app
        root = Box(bg=BG, orientation="vertical", padding=[dp(16), dp(12)], spacing=dp(8))

        header = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(8))
        header.add_widget(text_label("扫描设备", 18, True, INK))
        header.add_widget(action_button("刷新", app.scan_devices, "ghost", height=38, size_hint_x=None, width=dp(72)))
        header.add_widget(action_button("返回", app.go_home, "ghost", height=38, size_hint_x=None, width=dp(72)))
        root.add_widget(header)

        self.hint = text_label("点一个设备，会自动填好", 10, False, MUTED)
        root.add_widget(self.hint)

        scroll = ScrollView(size_hint=(1, 1))
        self.list_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(6), padding=[0, dp(4)])
        self.list_box.bind(minimum_height=self.list_box.setter("height"))
        scroll.add_widget(self.list_box)
        root.add_widget(scroll)
        self.add_widget(root)

    def show_devices(self, devices) -> None:
        self.list_box.clear_widgets()
        if not devices:
            self.list_box.add_widget(text_label("没扫到设备，请确认蓝牙已开启", 11, False, MUTED))
            return
        for device in devices:
            # 真实设备的名字可能是 None，需要处理一下
            name = device.name or "未知设备"
            label_text = f"{name} ({device.address})"
            self.list_box.add_widget(
                action_button(
                    label_text,
                    lambda d=device: self.app.pick_device(d),
                    "ghost",
                    height=64,
                )
            )

class LogScreen(Screen):
    def __init__(self, app: "DoorApp", **kw):
        super().__init__(**kw)
        self.app = app
        root = Box(bg=BG, orientation="vertical", padding=[dp(16), dp(12)], spacing=dp(8))

        header = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(8))
        header.add_widget(text_label("日志", 18, True, INK))
        header.add_widget(action_button("清空", self.clear, "ghost", height=38, size_hint_x=None, width=dp(66)))
        header.add_widget(action_button("返回", app.go_home, "ghost", height=38, size_hint_x=None, width=dp(66)))
        root.add_widget(header)

        scroll = ScrollView(size_hint=(1, 1))
        self.body = text_label("", 10, False, INK, halign="left")
        scroll.add_widget(self.body)
        root.add_widget(scroll)
        self.add_widget(root)

    def refresh(self) -> None:
        self.body.text = "\n".join(self.app.logs) or "(暂无日志)"

    def clear(self) -> None:
        self.app.logs.clear()
        self.refresh()

class DoorApp(App):
    title = "蓝牙门禁"

    def build(self):
        global FONT
        FONT = register_cjk_font()

        Window.clearcolor = BG
        try:
            Window.softinput_mode = "below_target"
        except Exception:
            pass

        self.settings = load()
        self.transport = create_transport()
        self.logs: list[str] = []
        self.busy = False
        self.devices = []
        self.door = DoorOpener(self.transport, self.settings, logger=self.log)
        self.log(f"启动，平台：{getattr(self.transport, 'name', 'unknown')}")

        self.sm = ScreenManager(transition=SlideTransition(duration=0.1))
        self.main = MainScreen(self, name="main")
        self.settings_screen = SettingsScreen(self, name="settings")
        self.scan_screen = ScanScreen(self, name="scan")
        self.log_screen = LogScreen(self, name="log")
        for screen in (self.main, self.settings_screen, self.scan_screen, self.log_screen):
            self.sm.add_widget(screen)

        Window.bind(on_key_down=self._on_key)
        self.main.refresh()
        return self.sm

    def _on_key(self, window, key, *_args) -> bool:
        if key == 27:
            self.go_home()
            return True
        return False

    def log(self, message: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        self.logs.append(f"[{stamp}] {message}")
        del self.logs[:-200]
        try:
            if self.sm.current == "log":
                Clock.schedule_once(lambda _dt: self.log_screen.refresh(), 0)
        except Exception:
            pass

    def set_status(self, text: str, detail: str = "") -> None:
        self.main.status.text = text
        self.main.status.color = MUTED
        if detail:
            self.main.detail.text = detail

    def _set_busy(self, busy: bool, text: str = "处理中…") -> None:
        self.busy = busy
        self.main.open_btn.disabled = busy
        self.main.open_btn.text = text if busy else "开 门"

    def go_home(self) -> None:
        self.main.refresh()
        self.sm.current = "main"

    def go_settings(self) -> None:
        self.settings_screen.refresh()
        self.sm.current = "settings"

    def go_log(self) -> None:
        self.log_screen.refresh()
        self.sm.current = "log"

    def go_scan(self) -> None:
        self.sm.current = "scan"
        if not self.devices:
            self.scan_devices()

    def open_door(self) -> None:
        if self.busy:
            return
        self._set_busy(True, "正在开门…")
        self.set_status("正在开门…", "连接中，请靠近门禁")
        threading.Thread(target=self._open_worker, name="open-door", daemon=True).start()

    def _open_worker(self) -> None:
        try:
            result = self.door.open()
            Clock.schedule_once(
                lambda _dt, r=result: self._open_done(True, f"已开门（{r['elapsed_ms']} ms）"),
                0,
            )
        except DoorError as exc:
            Clock.schedule_once(lambda _dt, e=exc: self._open_done(False, e.message, e.hint), 0)
        except Exception as exc:
            Clock.schedule_once(lambda _dt, e=exc: self._open_done(False, f"意外错误：{e}", ""), 0)

    def _open_done(self, ok: bool, status: str, hint: str = "") -> None:
        self._set_busy(False)
        self.main.status.text = status
        self.main.status.color = OK if ok else BAD
        self.main.detail.text = hint or describe(self.settings)
        self.log(("成功：" if ok else "失败：") + status + (f"（{hint}）" if hint else ""))

    def scan_devices(self) -> None:
        if self.busy:
            return
        self.scan_screen.hint.text = "扫描中，请稍等…"
        self._set_busy(True)
        self.scan_screen.list_box.clear_widgets()
        self.scan_screen.list_box.add_widget(text_label("扫描中…", 11, False, MUTED))

        def worker():
            try:
                timeout = float(self.settings.get("scan_timeout", 8) or 8)
                devices = self.transport.scan(timeout)
                self.devices = devices
                Clock.schedule_once(lambda _dt: self._scan_done(devices), 0)
            except BleError as exc:
                Clock.schedule_once(lambda _dt, e=exc: self._scan_failed(e), 0)
            except Exception as exc:
                Clock.schedule_once(lambda _dt, e=exc: self._scan_failed(BleError("扫描", str(e))), 0)

        threading.Thread(target=worker, name="scan", daemon=True).start()

    def _scan_done(self, devices) -> None:
        self._set_busy(False)
        self.scan_screen.hint.color = MUTED
        self.scan_screen.hint.text = f"扫到 {len(devices)} 个设备，点一个填进设置"
        self.scan_screen.show_devices(devices)
        self.log(f"扫描完成，{len(devices)} 个设备")

    def _scan_failed(self, exc: BleError) -> None:
        self._set_busy(False)
        self.scan_screen.hint.text = str(exc)
        self.scan_screen.hint.color = BAD
        self.log(f"扫描失败：{exc.message}")

    def pick_device(self, device) -> None:
        self.settings["device_address"] = device.address
        if device.name:
            self.settings["device_name"] = device.name
        save(self.settings)
        self.log(f"已选择设备 {device.name or '(未命名)'} {device.address}")
        self.go_settings()

    def probe_services(self) -> None:
        if self.busy:
            return
        self._set_busy(True)
        self.set_status("正在读取服务…", "连接后列出该设备的服务与特征值")

        def worker():
            try:
                mapping = self.door.probe()
                Clock.schedule_once(lambda _dt, m=mapping: self._probe_done(m), 0)
            except DoorError as exc:
                Clock.schedule_once(lambda _dt, e=exc: self._probe_failed(e), 0)
            except Exception as exc:
                Clock.schedule_once(lambda _dt, e=exc: self._probe_failed(DoorError("服务", str(exc))), 0)

        threading.Thread(target=worker, name="probe", daemon=True).start()

    def _probe_done(self, mapping: dict) -> None:
        self._set_busy(False)
        self.set_status("服务清单已写入日志", "参照日志填写 服务/写入 特征值 UUID")
        self.log("—— 服务清单 ——")
        for service, chars in mapping.items():
            self.log(f"服务 {service}")
            for char in chars:
                self.log(f"    {char}")
        self.go_log()

    def _probe_failed(self, exc: DoorError) -> None:
        self._set_busy(False)
        self.main.status.text = f"读取失败：{exc.message}"
        self.main.status.color = BAD
        self.main.detail.text = exc.hint
        self.log(f"读取服务失败：{exc}")

    def on_stop(self):
        try:
            self.door.close()
        except Exception:
            pass

    def on_pause(self):
        return True

def run() -> None:
    DoorApp().run()

if __name__ == "__main__":
    run()