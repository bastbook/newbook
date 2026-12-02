"""简易 UI（Kivy）- 美化版。"""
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
from kivy.graphics import Color, RoundedRectangle, Line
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

# --- 全局配色方案 (现代、柔和) ---
BG = (0.96, 0.97, 0.98, 1)  # 背景色：浅灰白
CARD_BG = (1.0, 1.0, 1.0, 1)  # 卡片/面板背景：纯白
INK = (0.11, 0.15, 0.20, 1)  # 主文字：深灰蓝
MUTED = (0.45, 0.50, 0.56, 1)  # 辅助文字：灰色
ACCENT = (0.23, 0.51, 0.96, 1)  # 主色调：高级蓝
ACCENT_DOWN = (0.18, 0.42, 0.85, 1)  # 按下时的蓝色
OK = (0.06, 0.60, 0.36, 1)  # 成功：深绿
BAD = (0.85, 0.25, 0.25, 1)  # 失败：柔和红
BORDER = (0.88, 0.90, 0.92, 1)  # 边框线颜色

KIND = {
    "primary": (ACCENT, (1, 1, 1, 1)),  # 主按钮：蓝底白字
    "ghost": (CARD_BG, INK),  # 次要按钮：白底黑字
    "danger": (CARD_BG, BAD),  # 危险按钮
}

FONT = "Roboto"
FONT_CANDIDATES = (
    "/system/fonts/NotoSansCJK-Regular.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)


def register_cjk_font() -> str:
    for candidate in FONT_CANDIDATES:
        path = Path(candidate)
        if path.exists():
            try:
                LabelBase.register(name="CJK", fn_regular=str(path))
                return "CJK"
            except Exception:
                pass
    return "Roboto"


# --- 自定义圆角卡片布局 ---
class Card(BoxLayout):
    def __init__(self, bg=CARD_BG, radius=16, **kw):
        super().__init__(**kw)
        with self.canvas.before:
            self._color = Color(*bg)
            self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(radius)])
        self.bind(pos=self._sync, size=self._sync)

    def _sync(self, *_):
        self._rect.pos = self.pos
        self._rect.size = self.size


# --- 自定义圆角按钮 ---
class ModernButton(Button):
    def __init__(self, bg_color, text_color, radius=12, **kw):
        super().__init__(**kw)
        self.background_normal = ""
        self.background_down = ""
        self.background_color = (0, 0, 0, 0)  # 隐藏默认背景
        self.color = text_color
        self.font_name = FONT
        self.font_size = sp(15)
        self.bold = True
        self._bg_color = bg_color
        self._radius = radius

        with self.canvas.before:
            self._color = Color(*bg_color)
            self._rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(radius)])

        self.bind(pos=self._sync, size=self._sync, state=self._on_state)

    def _sync(self, *_):
        self._rect.pos = self.pos
        self._rect.size = self.size

    def _on_state(self, instance, value):
        # 按下时颜色变深一点
        if value == 'down':
            r, g, b, a = self._bg_color
            self._color.rgba = (max(0, r - 0.1), max(0, g - 0.1), max(0, b - 0.1), a)
        else:
            self._color.rgba = self._bg_color


def text_label(text="", size=14, bold=False, color=INK, halign="left", wrap=True, **kw) -> Label:
    lbl = Label(
        text=text, font_name=FONT, font_size=sp(size), bold=bold, color=color,
        halign=halign, valign="middle", size_hint_y=None, **kw,
    )
    if wrap:
        lbl.bind(width=lambda inst, w: setattr(inst, "text_size", (w, None)))
        lbl.bind(texture_size=lambda inst, ts: setattr(inst, "height", ts[1] + dp(2)))
        Clock.schedule_once(lambda _dt: setattr(lbl, "text_size", (lbl.width, None)), 0)
    else:
        lbl.height = dp(size + 8)
    return lbl


def action_button(text, on_release, kind="primary", height=50, **kw) -> Button:
    bg, fg = KIND[kind]
    kw.setdefault("size_hint_y", None)
    kw.setdefault("height", dp(height))
    btn = ModernButton(bg_color=bg, text_color=fg, text=text, **kw)
    btn.bind(on_release=lambda *_: on_release())
    return btn


def field(label_text: str, value: str, hint: str = "", numeric: bool = False) -> tuple:
    box = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(75), spacing=dp(4))
    box.add_widget(text_label(label_text, 12, True, MUTED))

    # 输入框外框（带圆角）
    frame = Card(bg=(1, 1, 1, 1), radius=8, orientation="vertical", padding=[dp(2), dp(2)])

    ti = TextInput(
        text=value, multiline=False, font_name=FONT, font_size=sp(15),
        size_hint_y=None, height=dp(42), padding=[dp(10), dp(12)],
        background_normal="", background_active="", background_color=(0.98, 0.98, 0.98, 1),
        foreground_color=INK, cursor_color=ACCENT,
        input_filter="float" if numeric else None,
    )
    if hint: ti.hint_text = hint
    frame.add_widget(ti)
    box.add_widget(frame)
    return box, ti


# ---------------- 主界面 ----------------
class MainScreen(Screen):
    def __init__(self, app: "DoorApp", **kw):
        super().__init__(**kw)
        self.app = app
        root = BoxLayout(orientation="vertical", padding=[dp(20), dp(30)], spacing=dp(15))

        # 顶部信息区
        header = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(5))
        header.add_widget(text_label("蓝牙门禁", 26, True, INK))
        self.status = text_label("准备就绪", 16, True, MUTED)
        header.add_widget(self.status)
        self.detail = text_label("", 12, False, MUTED)
        header.add_widget(self.detail)
        root.add_widget(header)

        # 中间大按钮区
        self.open_btn = action_button("开 门", app.open_door, "primary", size_hint_y=1)
        # 让按钮文字大一点
        self.open_btn.font_size = sp(24)
        root.add_widget(self.open_btn)

        # 底部网格按钮区
        grid = GridLayout(cols=2, spacing=dp(12), size_hint_y=None, height=dp(120))
        grid.add_widget(action_button("设置", app.go_settings, "ghost", height=54))
        grid.add_widget(action_button("扫描设备", app.go_scan, "ghost", height=54))
        grid.add_widget(action_button("查看服务", app.probe_services, "ghost", height=54))
        grid.add_widget(action_button("日志", app.go_log, "ghost", height=54))
        root.add_widget(grid)

        self.add_widget(root)

    def refresh(self) -> None:
        self.detail.text = describe(self.app.settings)


# ---------------- 设置 ----------------
class SettingsScreen(Screen):
    def __init__(self, app: "DoorApp", **kw):
        super().__init__(**kw)
        self.app = app
        root = BoxLayout(orientation="vertical", padding=[dp(16), dp(16)], spacing=dp(10))

        # 顶部导航栏
        header = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        header.add_widget(text_label("设置", 20, True, INK))
        header.add_widget(action_button("返回", app.go_home, "ghost", height=40, size_hint_x=None, width=dp(72)))
        root.add_widget(header)

        scroll = ScrollView(size_hint=(1, 1))
        form = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(8), padding=[0, dp(10)])
        form.bind(minimum_height=form.setter("height"))

        cfg = app.settings
        self.inputs = {}

        specs = (
            ("device_address", "门禁 MAC 地址（推荐）", "AA:BB:CC:DD:EE:FF"),
            ("device_name", "或设备广播名", "DoorLock"),
            ("service_uuid", "服务 UUID", "0000ffe0-…"),
            ("write_uuid", "写入特征值 UUID（必填）", "0000ffe1-…"),
            ("payload_hex", "开门指令（十六进制）", "a50101"),
        )
        for key, label, hint in specs:
            box, ti = field(label, str(cfg.get(key, "")), hint)
            self.inputs[key] = ti
            form.add_widget(box)

        box, ti = field("文本指令（如无 Hex）", str(cfg.get("payload_text", "")), "OPEN")
        self.inputs["payload_text"] = ti
        form.add_widget(box)

        for key, label, hint in (
                ("connect_timeout", "连接超时 (秒)", "12"),
                ("write_timeout", "写入超时 (秒)", "4"),
                ("scan_timeout", "扫描时长 (秒)", "8"),
                ("open_delay", "写入后等待 (秒)", "0.2"),
        ):
            box, ti = field(label, str(cfg.get(key, "")), hint, numeric=True)
            self.inputs[key] = ti
            form.add_widget(box)

        self.response_btn = action_button(
            self._response_text(cfg.get("write_with_response", False)),
            self.toggle_response, "ghost", height=48,
        )
        form.add_widget(self.response_btn)

        form.add_widget(action_button("保存配置", self.save, "primary", height=54))
        scroll.add_widget(form)
        root.add_widget(scroll)

        self.hint_label = text_label("", 12, True, BAD, halign="center")
        root.add_widget(self.hint_label)
        self.add_widget(root)

    @staticmethod
    def _response_text(with_response: bool) -> str:
        return "写入方式：等待回执（更稳）" if with_response else "写入方式：无回执（更快）"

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
        self.hint_label.text = "保存成功"
        self.app.go_home()


# ---------------- 扫描 ----------------
class ScanScreen(Screen):
    def __init__(self, app: "DoorApp", **kw):
        super().__init__(**kw)
        self.app = app
        root = BoxLayout(orientation="vertical", padding=[dp(16), dp(16)], spacing=dp(10))

        header = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        header.add_widget(text_label("扫描设备", 20, True, INK))
        header.add_widget(action_button("刷新", app.scan_devices, "ghost", height=40, size_hint_x=None, width=dp(72)))
        header.add_widget(action_button("返回", app.go_home, "ghost", height=40, size_hint_x=None, width=dp(72)))
        root.add_widget(header)

        self.hint = text_label("请确保门禁已上电，并在 1~2 米内", 12, False, MUTED)
        root.add_widget(self.hint)

        scroll = ScrollView(size_hint=(1, 1))
        self.list_box = BoxLayout(orientation="vertical", size_hint_y=None, spacing=dp(8), padding=[0, dp(10)])
        self.list_box.bind(minimum_height=self.list_box.setter("height"))
        scroll.add_widget(self.list_box)
        root.add_widget(scroll)
        self.add_widget(root)

    def show_devices(self, devices) -> None:
        self.list_box.clear_widgets()
        if not devices:
            self.list_box.add_widget(text_label("没扫到设备", 13, False, MUTED))
            return
        for device in devices:
            name = device.name or "未知设备"
            btn = action_button(
                f"[b]{name}[/b]\n[color=#7f8c8d]{device.address}[/color]",
                lambda d=device: self.app.pick_device(d),
                "ghost", height=72,
            )
            btn.markup = True  # 允许使用粗体和颜色标签
            self.list_box.add_widget(btn)


# ---------------- 日志 ----------------
class LogScreen(Screen):
    def __init__(self, app: "DoorApp", **kw):
        super().__init__(**kw)
        self.app = app
        root = BoxLayout(orientation="vertical", padding=[dp(16), dp(16)], spacing=dp(10))

        header = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
        header.add_widget(text_label("运行日志", 20, True, INK))
        header.add_widget(action_button("清空", self.clear, "ghost", height=40, size_hint_x=None, width=dp(66)))
        header.add_widget(action_button("返回", app.go_home, "ghost", height=40, size_hint_x=None, width=dp(66)))
        root.add_widget(header)

        scroll = ScrollView(size_hint=(1, 1))
        # 给日志加个白色卡片背景
        card = Card(bg=CARD_BG, radius=12, orientation="vertical", padding=[dp(10), dp(10)])
        self.body = text_label("", 11, False, INK, halign="left")
        card.add_widget(self.body)
        scroll.add_widget(card)
        root.add_widget(scroll)
        self.add_widget(root)

    def refresh(self) -> None:
        self.body.text = "\n".join(self.app.logs) or "(暂无日志)"

    def clear(self) -> None:
        self.app.logs.clear()
        self.refresh()


# ---------------- App ----------------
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

        self.sm = ScreenManager(transition=SlideTransition(duration=0.15))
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
        if key == 27:  # Esc / Android 返回键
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
        self.main.open_btn.background_color = (0.7, 0.7, 0.7, 1) if busy else (0, 0, 0, 0)
        self.main.open_btn._bg_color = (0.7, 0.7, 0.7, 1) if busy else ACCENT
        self.main.open_btn._on_state(None, "normal")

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
        self.scan_screen.hint.text = "正在扫描，请稍等…"
        self._set_busy(True)
        self.scan_screen.list_box.clear_widgets()
        self.scan_screen.list_box.add_widget(text_label("扫描中…", 12, False, MUTED))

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
        self.scan_screen.hint.text = f"扫到 {len(devices)} 个设备，点选填入"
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


if __name__ == "__main__":
    DoorApp().run()
