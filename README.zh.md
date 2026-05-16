# umeko-py-thermal

[![PyPI](https://img.shields.io/pypi/v/umeko-py-thermal.svg)](https://pypi.org/project/umeko-py-thermal/)
[![Python](https://img.shields.io/pypi/pyversions/umeko-py-thermal.svg)](https://pypi.org/project/umeko-py-thermal/)

[English](README.md) | **中文**

用于 Umeko ESP32 热成像相机的 Python SDK。通过串口实时读取温度矩阵，无需编写 GUI 样板代码。

自动识别的传感器类型：

| 传感器 | 分辨率 | 数据格式 |
|--------|--------|----------|
| Heimann | 32×32 | `uint16` 原始值 → 转换为 `°C` |
| Melexis MLX90640 | 32×24 | `float` 直接为 `°C` |
| Melexis MLX90641 | 16×12 | `float` 直接为 `°C` |

---

## 安装

```bash
pip install umeko-py-thermal
```

需要 **Python ≥ 3.8**，依赖 `pyserial`、`numpy` 和 `Pillow`。

---

## 快速开始

```python
from umeko_thermal import ThermalCamera

# 自动检测串口
cam = ThermalCamera(auto_detect=True)
cam.connect()

# 流式读取 100 帧
for frame in cam.stream(max_frames=100):
    print(f"最高温={frame.max():.1f}°C  最低温={frame.min():.1f}°C")

cam.disconnect()
```

或使用上下文管理器（推荐）：

```python
from umeko_thermal import ThermalCamera

with ThermalCamera(port="COM3") as cam:      # Linux 用 "/dev/ttyUSB0"
    for frame in cam.stream(max_frames=200):
        mat = frame.to_numpy()                # 形状: (height, width)
        img = frame.to_image(scale=10, colormap="stream")
        img.save("thermal.png")
```

---

## 实时预览窗口

```python
with ThermalCamera(port="COM3") as cam:
    cam.show(scale=15, colormap="inferno")
```

打开一个阻塞式小窗口，实时渲染热成像流。

---

## 设备文件系统

相机内部 flash 可以存储 `.bin` 热成像快照：

```python
files = cam.list_files()          # [FileInfo(name="IMG_001.bin", size=2048, type="32x32")]
frame = cam.read_file("IMG_001.bin")
frame.to_image().save("snapshot.png")

cam.delete_file("IMG_001.bin")    # 删除指定文件
cam.clear_all_files()             # 一键清空全部快照
```

---

## API 速查

### ThermalCamera

| 方法 | 说明 |
|------|------|
| `cam.connect()` | 打开串口并启动后台响应读取线程 |
| `cam.disconnect()` | 安全关闭串口、停止流传输、清空缓冲区 |
| `cam.stream(max_frames=...)` | 生成器，逐帧产出 `ThermalFrame` |
| `cam.show(scale=...)` | 阻塞式实时预览窗口 |
| `cam.list_files()` | 列出设备上存储的 `.bin` 文件 |
| `cam.read_file(name)` | 读取并解析设备上的快照文件 |
| `cam.delete_file(name)` | 删除指定快照 |
| `cam.clear_all_files()` | 清空全部快照 |
| `cam.list_calibrations()` | 读取温度校准表 |
| `cam.reboot_to_bootloader()` | 重启进入 bootloader |
| `cam.reverse_screen_color()` | 反转设备屏幕颜色 |
| `cam.send_command(cmd)` | 发送原始命令（调试用） |

### ThermalFrame

| 属性 / 方法 | 返回 |
|-------------|------|
| `frame.data` | `list[list[float]]` 温度矩阵（°C） |
| `frame.width`、`frame.height` | 分辨率 |
| `frame.max()` | 最高温度 |
| `frame.min()` | 最低温度 |
| `frame.mean()` | 平均温度 |
| `frame.get(x, y)` | 指定像素温度 |
| `frame.to_numpy()` | `np.ndarray`，形状 `(height, width)` |
| `frame.to_image(scale=10, colormap="stream")` | `PIL.Image.Image`（RGB） |

内置色表：`stream`（默认）、`inferno`、`hot`、`viridis`、`turbo`、`classic`、`grey`、`grey_r`。

---

## 异常处理

```python
from umeko_thermal import ThermalCamera, ConnectionError, TimeoutError, FrameError

try:
    with ThermalCamera(port="COM3") as cam:
        frame = next(cam.stream(max_frames=1))
except ConnectionError as e:
    print(f"串口连接失败: {e}")
except TimeoutError as e:
    print(f"读取超时: {e}")
except FrameError as e:
    print(f"帧数据损坏: {e}")
```

---

## 文档

完整设计规范与通信协议定义见 [`docs/SDK.md`](docs/SDK.md)。

---

## 许可证

MIT
