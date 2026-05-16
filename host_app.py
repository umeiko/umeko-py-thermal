#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ESP32热成像设备 - 统一工具
整合功能：
1. 热成像监控 - 实时流传输、温度监测
2. 热成像图片管理 - 浏览、保存、删除热成像数据文件
3. 温度校准工具 - 温度校准区间管理
4. 串口调试器 - 串口实时输出和命令发送

顶部共享串口连接区域，下方tab切换不同功能
"""

import tkinter as tk
from tkinter import scrolledtext, messagebox, ttk, filedialog
import serial
import serial.tools.list_ports
import threading
import time
import re
import os
import sys
import math
import struct
import csv
from PIL import Image, ImageTk, ImageDraw, ImageFont
import io
from datetime import datetime


class UnifiedTool:
    def __init__(self, root):
        self.root = root
        self.root.title("ESP32热成像设备 - 统一工具")
        self.root.geometry("1050x850")
        self.root.minsize(1050, 850)

        # 串口相关（共享）
        self.serial_port = None
        self.is_running = False
        self.read_thread = None
        self.connected = False

        # 温度校准工具状态
        self.calibration_data = []
        self.waiting_for_response = False
        self.response_buffer = ""
        self.response_event = threading.Event()

        # 热成像图片管理工具状态
        self.photo_file_list = []
        self.photo_bin_data = {}
        self.photo_file_info = {}
        self.photo_current_image = None
        self.photo_current_filename = None
        self.photo_scanning = False
        
        # 热成像实时查看状态
        self.stream_is_streaming = False
        self.stream_thread = None
        self.stream_receive_buffer = b''
        self.stream_current_frame = None
        self.stream_current_tmax = None
        self.stream_current_tmin = None
        self.stream_last_image = None
        self.stream_frame_count = 0  # 用于喂狗计数
        self.stream_mouse_x = -1
        self.stream_mouse_y = -1
        self.stream_mouse_in_canvas = False
        self.stream_mode_active = False  # 流传输模式标志，为True时暂停日志输出
        # 显示选项
        self.stream_use_bilinear = True  # 是否使用双线性插值（默认启用）
        self.stream_rotation = 0  # 旋转角度：0, 90, 180, 270
        self.stream_hflip = False  # 水平翻转
        self.stream_vflip = False  # 垂直翻转
        self.stream_sensor_type_detected = False  # 是否已检测传感器型号
        # 热成像帧格式常量 - Heimann 32x32
        self.STREAM_FRAME_WIDTH = 32
        self.STREAM_FRAME_HEIGHT = 32
        self.STREAM_PIXEL_COUNT = 32 * 32
        self.STREAM_FRAME_SIZE = 32 * 32 * 2
        self.STREAM_TOTAL_FRAME_SIZE = 5 + 4 + 32 * 32 * 2 + 3  # BEGIN + META + DATA + END
        
        # 帧格式常量 - MLX90640 (32x24)
        self.FRAME_MARKER_MLX40_BEGIN = b'MLX40BEGIN'
        self.FRAME_MARKER_MLX40_END = b'MLX40END'
        self.MLX40_HEADER_SIZE = 10   # "MLX40BEGIN"
        self.MLX40_FOOTER_SIZE = 8    # "MLX40END"
        self.MLX40_META_SIZE = 8      # T_max_fp + T_min_fp (4+4 bytes float)
        self.MLX40_FRAME_WIDTH = 32
        self.MLX40_FRAME_HEIGHT = 24
        self.MLX40_PIXEL_COUNT = self.MLX40_FRAME_WIDTH * self.MLX40_FRAME_HEIGHT  # 768
        self.MLX40_FRAME_SIZE = self.MLX40_PIXEL_COUNT * 4  # 每个像素4字节 (float)
        self.MLX40_TOTAL_FRAME_SIZE = self.MLX40_HEADER_SIZE + self.MLX40_META_SIZE + self.MLX40_FRAME_SIZE + self.MLX40_FOOTER_SIZE
        
        # 帧格式常量 - MLX90641 (16x12)
        self.FRAME_MARKER_MLX41_BEGIN = b'MLX41BEGIN'
        self.FRAME_MARKER_MLX41_END = b'MLX41END'
        self.MLX41_HEADER_SIZE = 10   # "MLX41BEGIN"
        self.MLX41_FOOTER_SIZE = 8    # "MLX41END"
        self.MLX41_META_SIZE = 8      # T_max_fp + T_min_fp (4+4 bytes float)
        self.MLX41_FRAME_WIDTH = 16
        self.MLX41_FRAME_HEIGHT = 12
        self.MLX41_PIXEL_COUNT = self.MLX41_FRAME_WIDTH * self.MLX41_FRAME_HEIGHT  # 192
        self.MLX41_FRAME_SIZE = self.MLX41_PIXEL_COUNT * 4  # 每个像素4字节 (float)
        self.MLX41_TOTAL_FRAME_SIZE = self.MLX41_HEADER_SIZE + self.MLX41_META_SIZE + self.MLX41_FRAME_SIZE + self.MLX41_FOOTER_SIZE
        
        # 热成像色表数据
        self._setup_colormaps()
        # 热成像实时查看色表
        self.stream_color_map = self._create_stream_colormap()

        # 获取工具目录
        if getattr(sys, 'frozen', False):
            self.tool_dir = os.path.dirname(sys.executable)
        else:
            self.tool_dir = os.path.dirname(os.path.abspath(__file__))

        # 命令历史（共享）
        self.command_history = []
        self.history_index = -1
        self.temp_input = ""

        self.setup_ui()
        self.scan_ports()

    def setup_ui(self):
        """设置UI界面"""
        # ================= 顶部共享串口连接区域 =================
        conn_frame = tk.LabelFrame(self.root, text="串口连接", padx=10, pady=10,
                                   font=("Arial", 10, "bold"))
        conn_frame.pack(fill=tk.X, padx=10, pady=5)

        # 第一行：串口选择
        row1 = tk.Frame(conn_frame)
        row1.pack(fill=tk.X)

        tk.Label(row1, text="串口选择:").pack(side=tk.LEFT)

        self.port_var = tk.StringVar()
        self.port_combo = ttk.Combobox(row1, textvariable=self.port_var,
                                       width=30, state="readonly")
        self.port_combo.pack(side=tk.LEFT, padx=5)

        self.refresh_btn = tk.Button(row1, text="刷新端口",
                                     command=self.scan_ports, width=10)
        self.refresh_btn.pack(side=tk.LEFT, padx=5)

        self.auto_conn_btn = tk.Button(row1, text="自动连接",
                                       command=self.auto_connect,
                                       width=15, bg="#4CAF50", fg="white")
        self.auto_conn_btn.pack(side=tk.LEFT, padx=5)

        self.conn_btn = tk.Button(row1, text="连接",
                                  command=self.toggle_connection,
                                  width=10)
        self.conn_btn.pack(side=tk.LEFT, padx=5)

        self.status_label = tk.Label(row1, text="未连接",
                                     fg="red", font=("Arial", 10, "bold"))
        self.status_label.pack(side=tk.RIGHT, padx=10)

        # 第二行：串口信息
        row2 = tk.Frame(conn_frame)
        row2.pack(fill=tk.X, pady=(5, 0))

        self.port_info_label = tk.Label(row2, text="", fg="gray")
        self.port_info_label.pack(side=tk.LEFT)

        # ================= Tab容器 =================
        self.notebook = ttk.Notebook(self.root)
        self.notebook.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        # 创建四个tab页面（新顺序：热成像监控、热成像图片、温度校准、串口调试器）
        self.setup_stream_tab()
        self.setup_photo_tab()
        self.setup_temp_cal_tab()
        self.setup_factory_tab()
        
        # 绑定 Tab 切换事件 - 离开热成像监控 tab 时自动停止串流
        self.notebook.bind('<<NotebookTabChanged>>', self._on_tab_changed)

        # 状态栏
        self.status_bar = tk.Label(self.root, text="就绪", bd=1, relief=tk.SUNKEN, anchor=tk.W)
        self.status_bar.pack(side=tk.BOTTOM, fill=tk.X)

    # ================= Tab 4: 串口调试器 =================
    def setup_factory_tab(self):
        """设置串口调试器tab（原工厂测试tab，仅保留串口功能）"""
        self.factory_frame = tk.Frame(self.notebook)
        self.notebook.add(self.factory_frame, text="串口调试器")

        # 中部 - 实时显示区域
        display_frame = tk.LabelFrame(self.factory_frame, text="串口实时输出",
                                      padx=10, pady=10, font=("Arial", 10, "bold"))
        display_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        self.factory_output = scrolledtext.ScrolledText(
            display_frame, wrap=tk.WORD, font=("Consolas", 10),
            bg="#1e1e1e", fg="#d4d4d4", insertbackground="white"
        )
        self.factory_output.pack(fill=tk.BOTH, expand=True)
        self.factory_output.config(state=tk.DISABLED)

        # 串口调试输入区域
        debug_frame = tk.Frame(self.factory_frame, padx=10, pady=5)
        debug_frame.pack(fill=tk.X, padx=10, pady=(0, 5))

        tk.Label(debug_frame, text="调试命令:", font=("Arial", 9)).pack(side=tk.LEFT)

        self.factory_debug_entry = tk.Entry(debug_frame, font=("Consolas", 10))
        self.factory_debug_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        self.factory_debug_entry.bind("<Return>", lambda e: self.send_debug_command("factory"))
        self.factory_debug_entry.bind("<Up>", lambda e: self.on_debug_entry_up("factory"))
        self.factory_debug_entry.bind("<Down>", lambda e: self.on_debug_entry_down("factory"))

        self.factory_send_btn = tk.Button(debug_frame, text="发送",
                                          command=lambda: self.send_debug_command("factory"),
                                          width=10, bg="#4CAF50", fg="white")
        self.factory_send_btn.pack(side=tk.LEFT)

        # 清空输出按钮
        clear_frame = tk.Frame(self.factory_frame, padx=10, pady=5)
        clear_frame.pack(fill=tk.X, padx=10, pady=5)

        self.factory_clear_btn = tk.Button(clear_frame, text="清空输出",
                                           command=lambda: self.clear_output("factory"),
                                           width=12, height=2)
        self.factory_clear_btn.pack(side=tk.RIGHT, padx=5)

    # ================= Tab 2: 热成像图片管理 =================
    def setup_photo_tab(self):
        """设置热成像图片管理tab"""
        self.photo_frame = tk.Frame(self.notebook)
        self.notebook.add(self.photo_frame, text="热成像图片")

        # 主内容区域（左右分栏）
        main_frame = tk.Frame(self.photo_frame)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        # 左侧：文件列表
        left_frame = tk.LabelFrame(main_frame, text="文件列表",
                                   padx=10, pady=10, font=("Arial", 10, "bold"))
        left_frame.pack(side=tk.LEFT, fill=tk.Y, padx=(0, 5))

        # 文件列表框
        self.photo_listbox = tk.Listbox(left_frame, width=25, height=20)
        self.photo_listbox.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.photo_listbox.bind('<<ListboxSelect>>', self.on_photo_select)

        # 滚动条
        photo_scrollbar = ttk.Scrollbar(left_frame, orient="vertical",
                                         command=self.photo_listbox.yview)
        self.photo_listbox.configure(yscrollcommand=photo_scrollbar.set)
        photo_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # 刷新按钮
        self.photo_refresh_btn = tk.Button(left_frame, text="刷新列表",
                                           command=self.scan_photo_files,
                                           width=15, bg="#2196F3", fg="white",
                                           state=tk.DISABLED)
        self.photo_refresh_btn.pack(fill=tk.X, pady=(10, 5))

        # 中间：图像显示
        center_frame = tk.Frame(main_frame)
        center_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=5)

        # 图像显示画布
        self.photo_canvas_frame = tk.LabelFrame(center_frame, text="图像预览",
                                                padx=10, pady=10, font=("Arial", 10, "bold"))
        self.photo_canvas_frame.pack(fill=tk.BOTH, expand=True)

        self.photo_canvas = tk.Canvas(self.photo_canvas_frame, width=320, height=320,
                                      bg='black', highlightthickness=1,
                                      highlightbackground="#444")
        self.photo_canvas.pack(pady=10)

        # 进度条
        self.photo_progress = ttk.Progressbar(center_frame, mode='determinate')
        self.photo_progress.pack(fill=tk.X, pady=5)

        # 状态标签
        self.photo_status_label = tk.Label(center_frame, text="未连接",
                                           fg="gray", font=("Arial", 9))
        self.photo_status_label.pack()

        # 右侧：设置和操作
        right_frame = tk.LabelFrame(main_frame, text="图像设置与操作",
                                    padx=10, pady=10, font=("Arial", 10, "bold"))
        right_frame.pack(side=tk.RIGHT, fill=tk.Y, padx=(5, 0))

        # 色表选择
        tk.Label(right_frame, text="色表:", font=("Arial", 9)).pack(anchor=tk.W, pady=(0, 5))
        self.photo_cmap_var = tk.StringVar(value='经典')
        self.photo_cmap_names = ['经典', '涡流', '热力', '蓝紫', '黑红', '灰度', '反灰度']
        self.photo_cmap_combo = ttk.Combobox(right_frame, textvariable=self.photo_cmap_var,
                                              values=self.photo_cmap_names, width=12,
                                              state="readonly")
        self.photo_cmap_combo.pack(fill=tk.X, pady=(0, 15))
        self.photo_cmap_combo.bind('<<ComboboxSelected>>', self.update_photo_colormap)

        # 操作按钮
        tk.Label(right_frame, text="操作:", font=("Arial", 9)).pack(anchor=tk.W, pady=(0, 5))

        self.photo_save_img_btn = tk.Button(right_frame, text="保存图片",
                                            command=self.save_photo_image,
                                            width=15, bg="#4CAF50", fg="white",
                                            state=tk.DISABLED)
        self.photo_save_img_btn.pack(fill=tk.X, pady=5)

        self.photo_save_csv_btn = tk.Button(right_frame, text="保存CSV",
                                            command=self.save_photo_csv,
                                            width=15, bg="#2196F3", fg="white",
                                            state=tk.DISABLED)
        self.photo_save_csv_btn.pack(fill=tk.X, pady=5)

        self.photo_delete_btn = tk.Button(right_frame, text="删除文件",
                                          command=self.delete_photo_file,
                                          width=15, bg="#FF9800", fg="white",
                                          state=tk.DISABLED)
        self.photo_delete_btn.pack(fill=tk.X, pady=5)

        self.photo_clear_all_btn = tk.Button(right_frame, text="一键删除全部",
                                             command=self.clear_all_photos,
                                             width=15, bg="#f44336", fg="white",
                                             state=tk.DISABLED)
        self.photo_clear_all_btn.pack(fill=tk.X, pady=5)

        self.photo_bootloader_btn = tk.Button(right_frame, text="启动Bootloader",
                                              command=self.start_bootloader,
                                              width=15, bg="#9C27B0", fg="white",
                                              state=tk.DISABLED)
        self.photo_bootloader_btn.pack(fill=tk.X, pady=5)

        # 文件信息
        tk.Label(right_frame, text="文件信息:", font=("Arial", 9)).pack(anchor=tk.W, pady=(20, 5))
        self.photo_file_info_label = tk.Label(right_frame, text="无",
                                               fg="gray", justify=tk.LEFT,
                                               font=("Arial", 9))
        self.photo_file_info_label.pack(anchor=tk.W)

    def _setup_colormaps(self):
        """设置热成像色表"""
        # 经典色表 (黑-紫-红-黄-白)
        self.classicrgb = [(0, 0, 16), (0, 0, 24), (0, 0, 24), (0, 0, 33), (0, 0, 33), (0, 0, 41), (0, 0, 41), (0, 0, 49), (0, 0, 49), (0, 0, 57), (0, 0, 57), (0, 0, 66), (0, 0, 66), (0, 0, 74), (0, 0, 74), (0, 0, 82), (0, 0, 82), (0, 0, 90), (0, 0, 90), (0, 0, 99), (0, 0, 99), (0, 0, 107), (0, 0, 107), (0, 0, 115), (0, 0, 115), (0, 0, 123), (0, 0, 123), (0, 0, 132), (0, 0, 132), (0, 0, 140), (0, 0, 140), (0, 0, 140), (8, 0, 140), (8, 0, 132), (16, 0, 132), (16, 0, 132), (24, 0, 132), (24, 0, 123), (33, 0, 123), (33, 0, 123), (41, 0, 123), (41, 0, 115), (49, 0, 115), (49, 0, 115), (57, 0, 115), (57, 0, 107), (66, 0, 107), (66, 0, 107), (74, 0, 107), (74, 0, 99), (82, 0, 99), (82, 0, 99), (90, 0, 99), (90, 0, 90), (99, 0, 90), (99, 0, 90), (107, 0, 90), (107, 0, 82), (115, 0, 82), (115, 0, 82), (123, 0, 82), (123, 0, 74), (132, 0, 74), (132, 0, 74), (140, 0, 74), (140, 0, 66), (148, 0, 66), (148, 0, 66), (156, 0, 66), (156, 0, 57), (165, 0, 57), (165, 0, 57), (173, 0, 57), (173, 0, 49), (181, 0, 49), (181, 0, 49), (189, 0, 49), (189, 0, 41), (198, 0, 41), (198, 0, 41), (206, 0, 41), (206, 0, 33), (214, 0, 33), (214, 0, 33), (222, 0, 33), (222, 0, 24), (231, 0, 24), (231, 0, 24), (239, 0, 24), (239, 0, 16), (255, 0, 8), (255, 0, 8), (255, 4, 8), (255, 4, 8), (255, 8, 8), (255, 8, 8), (255, 12, 8), (255, 12, 8), (255, 16, 8), (255, 16, 0), (255, 20, 0), (255, 20, 0), (255, 24, 0), (255, 24, 0), (255, 28, 0), (255, 28, 0), (255, 32, 0), (255, 32, 0), (255, 36, 0), (255, 36, 0), (255, 40, 0), (255, 40, 0), (255, 44, 0), (255, 44, 0), (255, 48, 0), (255, 48, 0), (255, 52, 0), (255, 52, 0), (255, 56, 0), (255, 56, 0), (255, 60, 0), (255, 65, 0), (255, 69, 0), (255, 77, 0), (255, 81, 0), (255, 89, 0), (255, 93, 0), (255, 101, 0), (255, 105, 0), (255, 113, 0), (255, 117, 0), (255, 125, 0), (255, 130, 0), (255, 134, 0), (255, 142, 0), (255, 146, 0), (255, 154, 0), (255, 158, 0), (255, 166, 0), (255, 170, 0), (255, 178, 0), (255, 182, 0), (255, 190, 0), (255, 195, 0), (255, 203, 0)]
        # 填充到256
        while len(self.classicrgb) < 256:
            self.classicrgb.append((255, 255, 255))

        # 灰度色表
        self.greysrgb = [(i, i, i) for i in range(256)]

        # 反灰度色表
        self.greys_rrgb = [(255-i, 255-i, 255-i) for i in range(256)]

        # 热力色表 (黑-红-黄-白)
        self.hotrgb = []
        for i in range(256):
            if i < 85:
                r = int(i * 3)
                g = 0
                b = 0
            elif i < 170:
                r = 255
                g = int((i - 85) * 3)
                b = 0
            else:
                r = 255
                g = 255
                b = int((i - 170) * 3)
            self.hotrgb.append((r, g, b))

        # 黑红色表
        self.infernorgb = []
        for i in range(256):
            t = i / 255.0
            r = int(255 * min(1.0, t * 2.5))
            g = int(255 * max(0, min(1.0, (t - 0.3) * 2)))
            b = int(255 * max(0, min(1.0, (t - 0.6) * 2.5)))
            self.infernorgb.append((r, g, b))

        # 蓝紫色表 (类似 viridis)
        self.viridisrgb = []
        for i in range(256):
            t = i / 255.0
            r = int(68 + 187 * t)
            g = int(1 + 253 * t)
            b = int(84 + 171 * t)
            self.viridisrgb.append((r, g, b))

        # 涡流色表 (蓝-青-绿-黄-红)
        self.turborgb = []
        for i in range(256):
            t = i / 255.0
            r = int(128 + 127 * math.sin(t * math.pi * 2))
            g = int(128 + 127 * math.sin(t * math.pi * 2 + math.pi/2))
            b = int(128 + 127 * math.sin(t * math.pi * 2 + math.pi))
            self.turborgb.append((max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b))))

        self.cmaps = [self.classicrgb, self.turborgb, self.hotrgb,
                      self.viridisrgb, self.infernorgb, self.greysrgb, self.greys_rrgb]

    def _create_stream_colormap(self):
        """创建热成像实时查看色表 (黑-紫-蓝-青-绿-黄-橙-红-白)"""
        colormap = []
        for i in range(256):
            t = i / 255.0
            if t < 0.125:  # 黑 -> 紫
                r = int(128 * (t / 0.125))
                g = 0
                b = int(128 + 127 * (t / 0.125))
            elif t < 0.25:  # 紫 -> 蓝
                r = int(128 - 128 * ((t - 0.125) / 0.125))
                g = 0
                b = 255
            elif t < 0.375:  # 蓝 -> 青
                r = 0
                g = int(255 * ((t - 0.25) / 0.125))
                b = 255
            elif t < 0.5:  # 青 -> 绿
                r = 0
                g = 255
                b = int(255 - 255 * ((t - 0.375) / 0.125))
            elif t < 0.625:  # 绿 -> 黄
                r = int(255 * ((t - 0.5) / 0.125))
                g = 255
                b = 0
            elif t < 0.75:  # 黄 -> 橙
                r = 255
                g = int(255 - 128 * ((t - 0.625) / 0.125))
                b = 0
            elif t < 0.875:  # 橙 -> 红
                r = 255
                g = int(127 - 127 * ((t - 0.75) / 0.125))
                b = 0
            else:  # 红 -> 白
                r = 255
                g = int(128 * ((t - 0.875) / 0.125))
                b = int(128 * ((t - 0.875) / 0.125))
            colormap.append((r, g, b))
        return colormap

    def _stream_temp_to_color(self, temp, t_min, t_max):
        """将温度值映射到颜色"""
        if t_max <= t_min:
            t_max = t_min + 1
        normalized = int(255 * (temp - t_min) / (t_max - t_min))
        normalized = max(0, min(255, normalized))
        return self.stream_color_map[normalized]

    def _on_stream_interp_changed(self):
        """插值方式改变回调"""
        self.stream_use_bilinear = self.stream_bilinear_var.get()
        # 立即刷新显示
        if self.stream_current_frame is not None:
            self._update_stream_display()
    
    def _on_stream_flip_changed(self):
        """翻转状态改变回调"""
        self.stream_hflip = self.stream_hflip_var.get()
        self.stream_vflip = self.stream_vflip_var.get()
        # 立即刷新显示
        if self.stream_current_frame is not None:
            self._update_stream_display()
    
    def _set_stream_rotation(self, angle):
        """设置旋转角度"""
        self.stream_rotation = angle
        # 更新按钮状态
        self.stream_rot0_btn.config(relief=tk.SUNKEN if angle == 0 else tk.RAISED)
        self.stream_rot90_btn.config(relief=tk.SUNKEN if angle == 90 else tk.RAISED)
        self.stream_rot180_btn.config(relief=tk.SUNKEN if angle == 180 else tk.RAISED)
        self.stream_rot270_btn.config(relief=tk.SUNKEN if angle == 270 else tk.RAISED)
        # 立即刷新显示
        if self.stream_current_frame is not None:
            self._update_stream_display()
    
    def _create_stream_thermal_image(self, temp_matrix, t_min, t_max, width, height):
        """创建热成像图像 - 支持动态分辨率、插值选择、旋转和翻转"""
        # 获取矩阵实际尺寸
        matrix_height = len(temp_matrix)
        matrix_width = len(temp_matrix[0]) if matrix_height > 0 else 0
        
        # 创建原始分辨率的RGB图像
        img = Image.new('RGB', (matrix_width, matrix_height))
        pixels = img.load()
        
        for y in range(matrix_height):
            for x in range(matrix_width):
                temp = temp_matrix[y][x]
                color = self._stream_temp_to_color(temp, t_min, t_max)
                pixels[x, y] = color
        
        # 应用翻转（在旋转之前应用，这样翻转是基于原始图像的）
        if self.stream_hflip and self.stream_vflip:
            img = img.transpose(Image.FLIP_LEFT_RIGHT)
            img = img.transpose(Image.FLIP_TOP_BOTTOM)
        elif self.stream_hflip:
            img = img.transpose(Image.FLIP_LEFT_RIGHT)
        elif self.stream_vflip:
            img = img.transpose(Image.FLIP_TOP_BOTTOM)
        
        # 应用旋转
        if self.stream_rotation == 90:
            img = img.transpose(Image.ROTATE_270)
        elif self.stream_rotation == 180:
            img = img.transpose(Image.ROTATE_180)
        elif self.stream_rotation == 270:
            img = img.transpose(Image.ROTATE_90)
        
        # 确保最小尺寸
        if width < matrix_width:
            width = matrix_width
        if height < matrix_height:
            height = matrix_height
        
        # 选择插值方式
        interp_method = Image.BILINEAR if self.stream_use_bilinear else Image.NEAREST
        
        # 放大到目标尺寸
        img = img.resize((width, height), interp_method)
        return img

    def _on_tab_changed(self, event):
        """当切换 Tab 时，如果离开热成像监控 tab 且正在串流，则停止串流
        行为与点击停止按钮一致：发送 stop_stream，断开连接，500ms后重连
        """
        current_tab = self.notebook.select()
        # 如果当前 tab 不是 stream_frame 且正在串流，则调用 stream_stop 停止
        if str(current_tab) != str(self.stream_frame) and self.stream_is_streaming:
            self.stream_stop()

    # ================= Tab 1: 热成像监控 =================
    def setup_stream_tab(self):
        """设置热成像实时查看tab"""
        self.stream_frame = tk.Frame(self.notebook)
        self.notebook.add(self.stream_frame, text="热成像监控")
        
        # 主框架
        main_frame = tk.Frame(self.stream_frame)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)
        
        # 左侧控制面板
        left_frame = tk.Frame(main_frame, width=250)
        left_frame.pack(side=tk.LEFT, fill=tk.Y, padx=5)
        left_frame.pack_propagate(False)
        
        # 流控制
        stream_frame = tk.LabelFrame(left_frame, text="实时流传输")
        stream_frame.pack(fill=tk.X, pady=5)
        
        stream_btn_frame = tk.Frame(stream_frame)
        stream_btn_frame.pack(fill=tk.X, padx=5, pady=5)
        
        self.stream_start_btn = tk.Button(stream_btn_frame, text="▶ 开始", 
                                          command=self.stream_start, 
                                          bg='lightgreen', state='disabled')
        self.stream_start_btn.pack(side=tk.LEFT, padx=2, fill=tk.X, expand=True)
        
        self.stream_stop_btn = tk.Button(stream_btn_frame, text="⏹ 停止", 
                                         command=self.stream_stop, 
                                         bg='lightcoral', state='disabled')
        self.stream_stop_btn.pack(side=tk.LEFT, padx=2, fill=tk.X, expand=True)
        
        # 温度信息显示
        temp_frame = tk.LabelFrame(left_frame, text="温度信息")
        temp_frame.pack(fill=tk.X, pady=5)
        
        self.stream_tmax_label = tk.Label(temp_frame, text="最高温: --°C", 
                                          fg='red', font=('Arial', 12, 'bold'))
        self.stream_tmax_label.pack(anchor='w', padx=10, pady=2)
        
        self.stream_tmin_label = tk.Label(temp_frame, text="最低温: --°C", 
                                          fg='blue', font=('Arial', 12, 'bold'))
        self.stream_tmin_label.pack(anchor='w', padx=10, pady=2)
        
        self.stream_tcenter_label = tk.Label(temp_frame, text="中心温: --°C", 
                                             font=('Arial', 10))
        self.stream_tcenter_label.pack(anchor='w', padx=10, pady=2)
        
        self.stream_tmouse_label = tk.Label(temp_frame, text="鼠标位置: --°C", 
                                            font=('Arial', 10), fg='green')
        self.stream_tmouse_label.pack(anchor='w', padx=10, pady=2)
        
        # 操作按钮
        action_frame = tk.LabelFrame(left_frame, text="操作")
        action_frame.pack(fill=tk.X, pady=5)
        
        self.stream_save_btn = tk.Button(action_frame, text="💾 保存图像", 
                                         command=self.stream_save_image, 
                                         state='disabled')
        self.stream_save_btn.pack(fill=tk.X, padx=5, pady=2)
        
        self.stream_snapshot_btn = tk.Button(action_frame, text="📷 单次捕获", 
                                             command=self.stream_single_capture,
                                             state='disabled')
        self.stream_snapshot_btn.pack(fill=tk.X, padx=5, pady=2)
        
        # 显示设置
        display_frame = tk.LabelFrame(left_frame, text="显示设置")
        display_frame.pack(fill=tk.X, pady=5)
        
        # 插值方式选择
        self.stream_bilinear_var = tk.BooleanVar(value=True)
        self.stream_bilinear_chk = tk.Checkbutton(
            display_frame, 
            text="双线性插值\n(否则最近邻)", 
            variable=self.stream_bilinear_var,
            command=self._on_stream_interp_changed
        )
        self.stream_bilinear_chk.pack(anchor='w', padx=5, pady=2)
        
        # 翻转控制
        flip_frame = tk.Frame(display_frame)
        flip_frame.pack(fill=tk.X, padx=5, pady=2)
        
        self.stream_hflip_var = tk.BooleanVar(value=False)
        self.stream_hflip_chk = tk.Checkbutton(
            flip_frame,
            text="水平翻转",
            variable=self.stream_hflip_var,
            command=self._on_stream_flip_changed
        )
        self.stream_hflip_chk.pack(side=tk.LEFT, padx=(0, 10))
        
        self.stream_vflip_var = tk.BooleanVar(value=False)
        self.stream_vflip_chk = tk.Checkbutton(
            flip_frame,
            text="垂直翻转",
            variable=self.stream_vflip_var,
            command=self._on_stream_flip_changed
        )
        self.stream_vflip_chk.pack(side=tk.LEFT)
        
        # 旋转控制
        rot_frame = tk.LabelFrame(display_frame, text="图像旋转")
        rot_frame.pack(fill=tk.X, padx=5, pady=5)
        
        rot_btn_frame = tk.Frame(rot_frame)
        rot_btn_frame.pack(fill=tk.X, padx=2, pady=2)
        
        self.stream_rot0_btn = tk.Button(rot_btn_frame, text="0°", width=4,
                                         command=lambda: self._set_stream_rotation(0))
        self.stream_rot0_btn.pack(side=tk.LEFT, padx=1)
        
        self.stream_rot90_btn = tk.Button(rot_btn_frame, text="90°", width=4,
                                          command=lambda: self._set_stream_rotation(90))
        self.stream_rot90_btn.pack(side=tk.LEFT, padx=1)
        
        self.stream_rot180_btn = tk.Button(rot_btn_frame, text="180°", width=4,
                                           command=lambda: self._set_stream_rotation(180))
        self.stream_rot180_btn.pack(side=tk.LEFT, padx=1)
        
        self.stream_rot270_btn = tk.Button(rot_btn_frame, text="270°", width=4,
                                           command=lambda: self._set_stream_rotation(270))
        self.stream_rot270_btn.pack(side=tk.LEFT, padx=1)
        
        # 状态栏
        self.stream_status_label = tk.Label(left_frame, text="状态: 未连接", 
                                            fg='red', bd=1, relief=tk.SUNKEN)
        self.stream_status_label.pack(fill=tk.X, side=tk.BOTTOM, pady=5)
        
        # 初始化旋转按钮状态
        self._set_stream_rotation(0)
        
        # 右侧图像显示区
        right_frame = tk.Frame(main_frame, bd=2, relief=tk.GROOVE)
        right_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=5)
        
        # Canvas显示图像
        self.stream_canvas = tk.Canvas(right_frame, bg='black', 
                                       highlightthickness=0, cursor='crosshair')
        self.stream_canvas.pack(fill=tk.BOTH, expand=True)
        
        # 绑定鼠标事件
        self.stream_canvas.bind('<Motion>', self._on_stream_mouse_move)
        self.stream_canvas.bind('<Leave>', self._on_stream_mouse_leave)
        self.stream_canvas.bind('<Configure>', self._on_stream_canvas_resize)
        
        # 颜色刻度条
        self.stream_scale_canvas = tk.Canvas(right_frame, height=30, 
                                             bg='white', highlightthickness=0)
        self.stream_scale_canvas.pack(fill=tk.X, side=tk.BOTTOM)
        self.stream_scale_canvas.bind('<Configure>', lambda e: self._draw_stream_color_scale())
        
        # 显示初始提示
        self._show_stream_placeholder()

    def _show_stream_placeholder(self):
        """显示初始占位图像"""
        img = Image.new('RGB', (320, 320), color='black')
        from PIL import ImageDraw, ImageFont
        draw = ImageDraw.Draw(img)
        try:
            font = ImageFont.truetype("simhei.ttf", 20)
        except:
            font = ImageFont.load_default()
        text = "No Signal ..."
        bbox = draw.textbbox((0, 0), text, font=font)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        x = (320 - text_width) // 2
        y = (320 - text_height) // 2
        draw.text((x, y), text, fill='white', font=font)
        
        self.stream_current_image = ImageTk.PhotoImage(img)
        self.stream_canvas_image_id = self.stream_canvas.create_image(
            0, 0, anchor='nw', image=self.stream_current_image)

    def _draw_stream_color_scale(self):
        """绘制温度颜色刻度条"""
        self.stream_scale_canvas.delete('all')
        width = self.stream_scale_canvas.winfo_width()
        height = self.stream_scale_canvas.winfo_height()
        
        if width < 10 or height < 10:
            self.root.after(100, self._draw_stream_color_scale)
            return
        
        scale_img = Image.new('RGB', (width, height))
        pixels = scale_img.load()
        
        for x in range(width):
            idx = int(255 * x / max(1, width - 1))
            idx = max(0, min(255, idx))
            color = self.stream_color_map[idx]
            for y in range(height):
                pixels[x, y] = color
        
        self.stream_scale_photo = ImageTk.PhotoImage(scale_img)
        self.stream_scale_canvas.create_image(0, 0, anchor='nw', 
                                              image=self.stream_scale_photo)
        self.stream_scale_canvas.create_text(10, height//2, text="LOW", 
                                             fill='white', anchor='w')
        self.stream_scale_canvas.create_text(width-10, height//2, text="HIGH", 
                                             fill='white', anchor='e')

    # ================= Tab 3: 温度校准工具 =================
    def setup_temp_cal_tab(self):
        """设置温度校准工具tab"""
        self.temp_frame = tk.Frame(self.notebook)
        self.notebook.add(self.temp_frame, text="温度校准")

        # 主内容区域（左右分栏）
        main_frame = tk.Frame(self.temp_frame)
        main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        # 左侧：已有校准区间列表
        left_frame = tk.LabelFrame(main_frame, text="已存储的校准区间",
                                   padx=10, pady=10, font=("Arial", 10, "bold"))
        left_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 5))

        # 校准列表树形控件
        columns = ("id", "range", "gain", "offset")
        self.cal_tree = ttk.Treeview(left_frame, columns=columns,
                                     show="headings", height=10)
        self.cal_tree.heading("id", text="ID")
        self.cal_tree.heading("range", text="温度范围(°C)")
        self.cal_tree.heading("gain", text="增益")
        self.cal_tree.heading("offset", text="偏置")

        self.cal_tree.column("id", width=40, anchor="center")
        self.cal_tree.column("range", width=120, anchor="center")
        self.cal_tree.column("gain", width=80, anchor="center")
        self.cal_tree.column("offset", width=80, anchor="center")

        # 滚动条
        scrollbar = ttk.Scrollbar(left_frame, orient="vertical", command=self.cal_tree.yview)
        self.cal_tree.configure(yscrollcommand=scrollbar.set)

        self.cal_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        # 按钮区域
        btn_frame = tk.Frame(left_frame)
        btn_frame.pack(fill=tk.X, pady=(10, 0))

        self.refresh_cal_btn = tk.Button(btn_frame, text="刷新列表",
                                         command=self.read_calibration_list,
                                         width=12, bg="#2196F3", fg="white",
                                         state=tk.DISABLED)
        self.refresh_cal_btn.pack(side=tk.LEFT, padx=5)

        self.delete_cal_btn = tk.Button(btn_frame, text="删除选中",
                                        command=self.delete_selected_cal,
                                        width=12, bg="#f44336", fg="white",
                                        state=tk.DISABLED)
        self.delete_cal_btn.pack(side=tk.LEFT, padx=5)

        # 右侧：校准设置区域
        right_frame = tk.LabelFrame(main_frame, text="校准参数设置",
                                    padx=10, pady=10, font=("Arial", 10, "bold"))
        right_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(5, 0))

        # 温度区间设置
        range_frame = tk.LabelFrame(right_frame, text="1. 设置温度区间",
                                    padx=10, pady=10)
        range_frame.pack(fill=tk.X, pady=(0, 10))

        tk.Label(range_frame, text="最低温度(°C):").grid(row=0, column=0, sticky="w")
        self.lower_temp_entry = tk.Entry(range_frame, width=10)
        self.lower_temp_entry.grid(row=0, column=1, padx=5)
        self.lower_temp_entry.insert(0, "20.0")

        tk.Label(range_frame, text="最高温度(°C):").grid(row=0, column=2, sticky="w")
        self.upper_temp_entry = tk.Entry(range_frame, width=10)
        self.upper_temp_entry.grid(row=0, column=3, padx=5)
        self.upper_temp_entry.insert(0, "50.0")

        # 校准点1
        point1_frame = tk.LabelFrame(right_frame, text="2. 校准点1 (必须)",
                                     padx=10, pady=10)
        point1_frame.pack(fill=tk.X, pady=(0, 10))

        tk.Label(point1_frame, text="传感器读数(°C):").grid(row=0, column=0, sticky="w")
        self.raw1_entry = tk.Entry(point1_frame, width=10)
        self.raw1_entry.grid(row=0, column=1, padx=5)

        tk.Label(point1_frame, text="实际温度(°C):").grid(row=0, column=2, sticky="w")
        self.actual1_entry = tk.Entry(point1_frame, width=10)
        self.actual1_entry.grid(row=0, column=3, padx=5)

        # 校准点2
        point2_frame = tk.LabelFrame(right_frame, text="3. 校准点2 (可选,用于线性拟合)",
                                     padx=10, pady=10)
        point2_frame.pack(fill=tk.X, pady=(0, 10))

        self.use_point2_var = tk.BooleanVar(value=False)
        self.use_point2_chk = tk.Checkbutton(point2_frame, text="启用第二点校准",
                                              variable=self.use_point2_var,
                                              command=self.toggle_point2)
        self.use_point2_chk.grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 5))

        tk.Label(point2_frame, text="传感器读数(°C):").grid(row=1, column=0, sticky="w")
        self.raw2_entry = tk.Entry(point2_frame, width=10, state="disabled")
        self.raw2_entry.grid(row=1, column=1, padx=5)

        tk.Label(point2_frame, text="实际温度(°C):").grid(row=1, column=2, sticky="w")
        self.actual2_entry = tk.Entry(point2_frame, width=10, state="disabled")
        self.actual2_entry.grid(row=1, column=3, padx=5)

        # 计算结果显示
        result_frame = tk.LabelFrame(right_frame, text="计算结果",
                                     padx=10, pady=10)
        result_frame.pack(fill=tk.X, pady=(0, 10))

        self.calc_result_label = tk.Label(result_frame, text="等待输入...",
                                          font=("Arial", 10), fg="gray")
        self.calc_result_label.pack()

        # 操作按钮
        action_frame = tk.Frame(right_frame)
        action_frame.pack(fill=tk.X, pady=(10, 0))

        self.calc_btn = tk.Button(action_frame, text="计算参数",
                                  command=self.calculate_params,
                                  width=12, bg="#FF9800", fg="white")
        self.calc_btn.pack(side=tk.LEFT, padx=5)

        self.add_cal_btn = tk.Button(action_frame, text="添加到设备",
                                     command=self.add_calibration,
                                     width=12, bg="#4CAF50", fg="white",
                                     state=tk.DISABLED)
        self.add_cal_btn.pack(side=tk.LEFT, padx=5)

        self.clear_cal_btn = tk.Button(action_frame, text="清空输入",
                                       command=self.clear_cal_inputs,
                                       width=12)
        self.clear_cal_btn.pack(side=tk.LEFT, padx=5)

        # 底部：串口输出区域
        output_frame = tk.LabelFrame(self.temp_frame, text="串口输出",
                                     padx=10, pady=10, font=("Arial", 10, "bold"))
        output_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)

        self.temp_output = scrolledtext.ScrolledText(
            output_frame, wrap=tk.WORD, font=("Consolas", 9),
            bg="#1e1e1e", fg="#d4d4d4", insertbackground="white",
            height=8
        )
        self.temp_output.pack(fill=tk.BOTH, expand=True)
        self.temp_output.config(state=tk.DISABLED)

        # 计算用的临时变量
        self.calculated_gain = 1.0
        self.calculated_offset = 0.0

    # ================= 公共方法：串口操作 =================
    def scan_ports(self):
        """扫描可用串口，并自动选择一个合适的设备（不自动连接）"""
        ports = serial.tools.list_ports.comports()
        port_list = []
        
        # 构建端口列表
        for port in ports:
            desc = f"{port.device} - {port.description}"
            port_list.append(desc)
        
        self.port_combo['values'] = port_list if port_list else ["无可用串口"]
        
        # 自动选择一个合适的端口（非蓝牙、非COM1优先）
        if port_list:
            selected_idx = self._select_preferred_port(ports)
            self.port_combo.current(selected_idx)
        
        return ports
    
    def _select_preferred_port(self, ports):
        """选择首选端口，返回索引
        策略：排除蓝牙设备，优先非COM1，如果只有COM1则选COM1
        """
        if not ports:
            return 0
        
        # 过滤掉蓝牙设备
        filtered_ports = []
        for i, port in enumerate(ports):
            desc_upper = port.description.upper()
            if "蓝牙" in port.description or "BLUETOOTH" in desc_upper:
                continue
            filtered_ports.append((i, port))
        
        if not filtered_ports:
            # 所有端口都是蓝牙，返回第一个
            return 0
        
        # 优先选择非COM1的端口
        for idx, port in filtered_ports:
            if port.device != "COM1":
                return idx
        
        # 只有COM1，返回第一个可用的
        return filtered_ports[0][0]

    def auto_connect(self):
        """自动连接串口设备
        逻辑：默认不选COM1，除非没有其他COM口
        排除描述符中包含"蓝牙"或"Bluetooth"的串口
        """
        ports = serial.tools.list_ports.comports()
        
        # 过滤掉蓝牙设备和COM1（如果有其他端口）
        filtered_ports = []
        for port in ports:
            desc_upper = port.description.upper()
            # 排除蓝牙设备
            if "蓝牙" in port.description or "BLUETOOTH" in desc_upper:
                continue
            filtered_ports.append(port)
        
        if not filtered_ports:
            messagebox.showwarning("未找到设备", "未检测到可用的串口设备，请检查连接！")
            return
        
        # 选择策略：优先选择非COM1的端口，如果只有COM1则选择COM1
        selected_port = None
        non_com1_ports = [p for p in filtered_ports if p.device != "COM1"]
        
        if non_com1_ports:
            # 有非COM1端口，优先选择第一个
            selected_port = non_com1_ports[0]
        elif filtered_ports:
            # 只有COM1或其他端口
            selected_port = filtered_ports[0]
        
        if selected_port:
            for i, p in enumerate(self.port_combo['values']):
                if selected_port.device in p:
                    self.port_combo.current(i)
                    break

            if not self.connected:
                self.toggle_connection()
            else:
                self.disconnect()
                time.sleep(0.5)
                self.toggle_connection()
        else:
            messagebox.showwarning("未找到设备", "未检测到可用的串口设备，请检查连接！")

    def get_selected_port(self):
        """获取选择的串口设备名"""
        selected = self.port_var.get()
        if selected and " - " in selected:
            return selected.split(" - ")[0]
        return selected if selected != "无可用串口" else None

    def toggle_connection(self):
        """切换连接状态"""
        if self.connected:
            self.disconnect()
        else:
            self.connect()

    def connect(self):
        """连接串口"""
        port = self.get_selected_port()
        if not port:
            messagebox.showerror("错误", "请选择有效的串口！")
            return

        try:
            self.serial_port = serial.Serial(
                port=port,
                baudrate=115200,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                timeout=0.1
            )

            self.connected = True
            self.is_running = True
            self.conn_btn.config(text="断开", bg="#f44336")
            self.status_label.config(text="已连接", fg="green")
            self.status_bar.config(text=f"已连接到 {port} @ 115200")

            # 启用温度校准按钮
            self.refresh_cal_btn.config(state=tk.NORMAL)
            self.delete_cal_btn.config(state=tk.NORMAL)
            self.add_cal_btn.config(state=tk.NORMAL)

            # 启用热成像图片管理按钮
            self.photo_refresh_btn.config(state=tk.NORMAL)
            self.photo_save_img_btn.config(state=tk.NORMAL if self.photo_current_image else tk.DISABLED)
            self.photo_save_csv_btn.config(state=tk.NORMAL if self.photo_current_filename else tk.DISABLED)
            self.photo_delete_btn.config(state=tk.NORMAL if self.photo_current_filename else tk.DISABLED)
            self.photo_clear_all_btn.config(state=tk.NORMAL)
            self.photo_bootloader_btn.config(state=tk.NORMAL)

            # 启用热成像实时查看按钮
            self.stream_start_btn.config(state='normal')
            self.stream_stop_btn.config(state='disabled')
            self.stream_save_btn.config(state='normal')
            self.stream_snapshot_btn.config(state='normal')
            self.stream_status_label.config(text="状态: 已连接", fg='green')

            # 启动读取线程
            self.read_thread = threading.Thread(target=self.read_serial, daemon=True)
            self.read_thread.start()

            self.log_all(f"[系统] 成功连接到 {port}\n")

        except Exception as e:
            messagebox.showerror("连接失败", f"无法连接串口: {str(e)}")

    def disconnect(self):
        """断开串口连接"""
        self.is_running = False
        self.connected = False

        if self.serial_port:
            try:
                self.serial_port.close()
            except:
                pass
            self.serial_port = None

        self.conn_btn.config(text="连接", bg="#f0f0f0")
        self.status_label.config(text="未连接", fg="red")
        self.status_bar.config(text="已断开")

        # 清空温度校准 tab 的输出框
        try:
            self.temp_output.config(state=tk.NORMAL)
            self.temp_output.delete(1.0, tk.END)
            self.temp_output.config(state=tk.DISABLED)
        except:
            pass

        # 禁用温度校准按钮
        self.refresh_cal_btn.config(state=tk.DISABLED)
        self.delete_cal_btn.config(state=tk.DISABLED)
        self.add_cal_btn.config(state=tk.DISABLED)

        # 禁用热成像图片管理按钮
        self.photo_refresh_btn.config(state=tk.DISABLED)
        self.photo_save_img_btn.config(state=tk.DISABLED)
        self.photo_save_csv_btn.config(state=tk.DISABLED)
        self.photo_delete_btn.config(state=tk.DISABLED)
        self.photo_clear_all_btn.config(state=tk.DISABLED)
        self.photo_bootloader_btn.config(state=tk.DISABLED)

        # 禁用热成像实时查看按钮并停止流传输（传入标志避免递归）
        self.stream_stop(from_disconnect=True)
        self.stream_start_btn.config(state='disabled')
        self.stream_stop_btn.config(state='disabled')
        self.stream_save_btn.config(state='disabled')
        self.stream_snapshot_btn.config(state='disabled')
        self.stream_status_label.config(text="状态: 未连接", fg='red')

        self.log_all("[系统] 串口已断开\n")

    def read_serial(self):
        """串口读取线程"""
        while self.is_running and self.serial_port:
            try:
                if self.serial_port.in_waiting > 0:
                    # 流传输模式下：丢弃数据（由专门线程处理）
                    if self.stream_mode_active:
                        self.serial_port.read(min(self.serial_port.in_waiting, 4096))
                        time.sleep(0.001)
                        continue
                    
                    # 非流传输模式：正常读取并显示
                    # 但限制每次读取量，避免一次性处理太多数据
                    to_read = min(self.serial_port.in_waiting, 2048)
                    data = self.serial_port.read(to_read)
                    try:
                        text = data.decode('utf-8', errors='replace')
                        self.log_all(text)
                        if self.waiting_for_response:
                            self.response_buffer += text
                    except:
                        pass
                time.sleep(0.01)
            except Exception as e:
                if self.is_running:
                    self.log_all(f"[错误] 读取串口失败: {str(e)}\n")
                break

    def log_all(self, text):
        """输出到所有文本框"""
        self.log_output("factory", text)
        self.log_output("temp", text)

    def log_output(self, tab, text):
        """输出到指定tab的文本框"""
        if tab == "factory":
            widget = self.factory_output
        elif tab == "temp":
            widget = self.temp_output
        else:
            return

        widget.config(state=tk.NORMAL)
        widget.insert(tk.END, text)
        widget.see(tk.END)
        widget.config(state=tk.DISABLED)

    def clear_output(self, tab):
        """清空指定tab的输出"""
        if tab == "factory":
            widget = self.factory_output
        else:
            return

        widget.config(state=tk.NORMAL)
        widget.delete(1.0, tk.END)
        widget.config(state=tk.DISABLED)

    def send_command(self, cmd, add_crlf=True):
        """发送命令到串口"""
        if self.serial_port and self.connected:
            try:
                if add_crlf:
                    full_cmd = f"{cmd}\r\n"
                else:
                    full_cmd = f"{cmd}\n"
                self.serial_port.write(full_cmd.encode('utf-8'))
                self.log_all(f"[发送] {cmd}\n")
                return True
            except Exception as e:
                self.log_all(f"[错误] 发送失败: {str(e)}\n")
                return False
        else:
            messagebox.showwarning("未连接", "请先连接串口！")
            return False

    def send_debug_command(self, tab):
        """发送调试命令"""
        if tab == "factory":
            entry = self.factory_debug_entry
        else:
            return

        cmd = entry.get().strip()
        if not cmd:
            return

        # 添加到历史记录
        if not self.command_history or self.command_history[-1] != cmd:
            self.command_history.append(cmd)
            if len(self.command_history) > 50:
                self.command_history.pop(0)

        self.history_index = -1
        self.temp_input = ""

        if self.send_command(cmd):
            entry.delete(0, tk.END)

    def on_debug_entry_up(self, tab):
        """上键 - 显示上一条历史命令"""
        if tab == "factory":
            entry = self.factory_debug_entry
        else:
            return "break"

        if not self.command_history:
            return "break"

        if self.history_index == -1:
            self.temp_input = entry.get()

        if self.history_index < len(self.command_history) - 1:
            self.history_index += 1
            cmd = self.command_history[-(self.history_index + 1)]
            entry.delete(0, tk.END)
            entry.insert(0, cmd)

        return "break"

    def on_debug_entry_down(self, tab):
        """下键 - 显示下一条历史命令"""
        if tab == "factory":
            entry = self.factory_debug_entry
        else:
            return "break"

        if not self.command_history or self.history_index == -1:
            return "break"

        self.history_index -= 1

        if self.history_index == -1:
            entry.delete(0, tk.END)
            entry.insert(0, self.temp_input)
        elif self.history_index >= 0:
            cmd = self.command_history[-(self.history_index + 1)]
            entry.delete(0, tk.END)
            entry.insert(0, cmd)

        return "break"

    def get_content_after_last_cmd(self):
        """获取上次发送命令后的所有输出内容"""
        try:
            if hasattr(self, 'last_cmd_end_pos'):
                return self.factory_output.get(self.last_cmd_end_pos, tk.END)
            else:
                return self.factory_output.get(1.0, tk.END)
        except:
            return self.factory_output.get(1.0, tk.END)

    # ================= 工厂测试工具方法 =================
    def color_reverse(self):
        """反转屏幕颜色"""
        if not self.connected:
            messagebox.showwarning("未连接", "请先连接串口！")
            return

        self.log_output("factory", "\n" + "=" * 50 + "\n")
        self.log_output("factory", "[命令] 发送反转屏幕颜色命令...\n")
        self.send_command("color_reverse -r")

    # ================= 温度校准工具方法 =================
    def toggle_point2(self):
        """切换第二点校准的启用状态"""
        if self.use_point2_var.get():
            self.raw2_entry.config(state="normal")
            self.actual2_entry.config(state="normal")
        else:
            self.raw2_entry.config(state="disabled")
            self.actual2_entry.config(state="disabled")

    def read_calibration_list(self):
        """读取设备上的校准列表"""
        if not self.connected:
            return

        self.status_bar.config(text="正在读取校准列表...")
        self.last_list_cmd_pos = self.temp_output.index(tk.END)
        self.send_command("cal list")
        self.root.after(500, self.parse_calibration_list)

    def parse_calibration_list(self):
        """解析校准列表响应"""
        if hasattr(self, 'last_list_cmd_pos'):
            content = self.temp_output.get(self.last_list_cmd_pos, tk.END)
        else:
            content = self.temp_output.get(1.0, tk.END)

        for item in self.cal_tree.get_children():
            self.cal_tree.delete(item)

        self.calibration_data = []

        pattern = r'ID:\s*(\d+),\s*Range:\s*\[([\d.]+),\s*([\d.]+)\]C,\s*Gain:\s*([\d.]+),\s*Offset:\s*([\d.-]+)'
        matches = re.findall(pattern, content)

        for match in matches:
            cal_id, lower, upper, gain, offset = match
            cal_info = {
                'id': int(cal_id),
                'lower': float(lower),
                'upper': float(upper),
                'gain': float(gain),
                'offset': float(offset)
            }
            self.calibration_data.append(cal_info)

            self.cal_tree.insert("", "end", values=(
                cal_id,
                f"{lower} ~ {upper}",
                gain,
                offset
            ))

        if not matches:
            if "No active" in content or "没有" in content:
                self.cal_tree.insert("", "end", values=("-", "无校准区间", "-", "-"))

        self.status_bar.config(text=f"已读取 {len(self.calibration_data)} 个校准区间")

    def delete_selected_cal(self):
        """删除选中的校准区间"""
        selected = self.cal_tree.selection()
        if not selected:
            messagebox.showwarning("未选择", "请先选择要删除的校准区间！")
            return

        item = self.cal_tree.item(selected[0])
        cal_id = item['values'][0]

        if cal_id == "-":
            return

        if messagebox.askyesno("确认删除", f"确定要删除校准区间 ID {cal_id} 吗？"):
            self.send_command(f"cal del {cal_id}")
            self.root.after(500, self.read_calibration_list)

    def calculate_params(self):
        """计算校准参数"""
        try:
            lower = float(self.lower_temp_entry.get())
            upper = float(self.upper_temp_entry.get())

            if lower >= upper:
                messagebox.showerror("错误", "最低温度必须小于最高温度！")
                return

            raw1 = self.raw1_entry.get().strip()
            actual1 = self.actual1_entry.get().strip()

            if not raw1 or not actual1:
                messagebox.showerror("错误", "请填写校准点1的数据！")
                return

            raw1 = float(raw1)
            actual1 = float(actual1)

            if not (lower <= raw1 <= upper):
                messagebox.showerror("错误",
                    f"传感器读数 {raw1}°C 不在设置的区间 [{lower}, {upper}] 内！\n"
                    f"请确保传感器读数在设定的温度区间内。")
                return

            if self.use_point2_var.get():
                raw2 = self.raw2_entry.get().strip()
                actual2 = self.actual2_entry.get().strip()

                if not raw2 or not actual2:
                    messagebox.showerror("错误", "请填写校准点2的数据，或取消勾选第二点！")
                    return

                raw2 = float(raw2)
                actual2 = float(actual2)

                if not (lower <= raw2 <= upper):
                    messagebox.showerror("错误",
                        f"传感器读数2 {raw2}°C 不在设置的区间 [{lower}, {upper}] 内！")
                    return

                if abs(raw1 - raw2) < 0.001:
                    messagebox.showerror("错误", "两个校准点的传感器读数不能相同！")
                    return

                self.calculated_gain = (actual2 - actual1) / (raw2 - raw1)
                self.calculated_offset = actual1 - raw1 * self.calculated_gain

                method = "线性拟合（两点）"
            else:
                self.calculated_gain = 1.0
                self.calculated_offset = actual1 - raw1
                method = "偏置校准（单点）"

            result_text = f"{method}\n增益: {self.calculated_gain:.4f}, 偏置: {self.calculated_offset:.4f}"
            self.calc_result_label.config(text=result_text, fg="green")
            self.add_cal_btn.config(state=tk.NORMAL)
            self.status_bar.config(text="参数计算完成，点击'添加到设备'")

        except ValueError as e:
            messagebox.showerror("错误", f"输入数据格式错误: {str(e)}\n请确保所有输入都是有效的数字！")

    def add_calibration(self):
        """添加校准区间到设备"""
        try:
            lower = float(self.lower_temp_entry.get())
            upper = float(self.upper_temp_entry.get())

            for cal in self.calibration_data:
                if not (upper < cal['lower'] or lower > cal['upper']):
                    if messagebox.askyesno("区间重叠",
                        f"设置的区间 [{lower}, {upper}] 与现有区间 {cal['lower']}~{cal['upper']} 重叠！\n\n"
                        f"是否先删除现有区间 ID {cal['id']} 后再添加？"):
                        self.send_command(f"cal del {cal['id']}")
                        self.root.after(500, self.do_add_calibration, lower, upper)
                    return

            self.do_add_calibration(lower, upper)

        except Exception as e:
            messagebox.showerror("错误", f"添加校准失败: {str(e)}")

    def do_add_calibration(self, lower, upper):
        """执行添加校准"""
        self.last_add_cmd_pos = self.temp_output.index(tk.END)
        self.send_command(f"cal add {lower} {upper} {self.calculated_offset} {self.calculated_gain}")
        self.status_bar.config(text="正在添加校准区间...")
        self.root.after(500, self.check_add_result)

    def check_add_result(self):
        """检查添加结果"""
        if hasattr(self, 'last_add_cmd_pos'):
            content = self.temp_output.get(self.last_add_cmd_pos, tk.END)
        else:
            content = self.temp_output.get(1.0, tk.END)

        if "Success:" in content:
            messagebox.showinfo("成功", "校准区间添加成功！")
            self.clear_cal_inputs()
            self.read_calibration_list()
        elif "Error:" in content:
            error_match = re.search(r'Error:\s*(.+)', content)
            error_msg = error_match.group(1) if error_match else "添加失败，请检查参数！"
            messagebox.showerror("失败", f"添加校准区间失败:\n{error_msg}")
            self.status_bar.config(text="添加失败")

    def clear_cal_inputs(self):
        """清空输入"""
        self.lower_temp_entry.delete(0, tk.END)
        self.lower_temp_entry.insert(0, "20.0")
        self.upper_temp_entry.delete(0, tk.END)
        self.upper_temp_entry.insert(0, "50.0")
        self.raw1_entry.delete(0, tk.END)
        self.actual1_entry.delete(0, tk.END)
        self.raw2_entry.delete(0, tk.END)
        self.actual2_entry.delete(0, tk.END)
        self.use_point2_var.set(False)
        self.toggle_point2()
        self.calc_result_label.config(text="等待输入...", fg="gray")
        self.add_cal_btn.config(state=tk.DISABLED)
        self.calculated_gain = 1.0
        self.calculated_offset = 0.0

    # ================= 热成像图片管理方法 =================
    def scan_photo_files(self):
        """扫描设备中的热成像文件"""
        if not self.connected or self.photo_scanning:
            return
        
        self.photo_scanning = True
        self.photo_status_label.config(text="正在扫描...", fg="orange")
        self.photo_progress['value'] = 0
        
        # 清空现有数据
        self.photo_file_list = []
        self.photo_bin_data = {}
        self.photo_file_info = {}
        self.photo_listbox.delete(0, tk.END)
        
        threading.Thread(target=self._do_scan_photos, daemon=True).start()

    def _do_scan_photos(self):
        """在后台线程扫描文件"""
        try:
            # 文件大小定义
            BIN_SIZE_32x32 = 32 * 32 * 2  # 2048 bytes (32x32 uint16)
            BIN_SIZE_24x32 = 24 * 32 * 4  # 3072 bytes (24x32 float)
            BIN_SIZE_12x16 = 12 * 16 * 4  # 768 bytes (12x16 float)
            
            # 清空缓冲区
            self.serial_port.reset_input_buffer()
            time.sleep(0.05)
            
            # 临时设置阻塞模式读取ls响应
            old_timeout = self.serial_port.timeout
            self.serial_port.timeout = 2.0  # 2秒阻塞读取
            
            try:
                self.serial_port.write(b'ls\r\n')
                
                # 使用readlines读取所有行
                lines = []
                start_time = time.time()
                while time.time() - start_time < 3.0:
                    try:
                        line = self.serial_port.readline()
                        if line:
                            lines.append(line.decode(errors='ignore'))
                            # 收到Total行表示列表结束
                            if b'Total:' in line:
                                break
                    except:
                        break
                
                print(f"[DEBUG] Parsed {len(lines)} lines from ls")
                for i, line in enumerate(lines):
                    print(f"  [{i}] {repr(line)}")
            finally:
                # 恢复原来的超时设置
                self.serial_port.timeout = old_timeout
            
            bin_files = []
            file_sizes = {}
            
            for line in lines:
                # 更宽松的匹配条件
                if 'File:' in line and 'Size:' in line:
                    try:
                        # 提取文件名: File: xxx.bin
                        fname_part = line.split('File:')[1].split(',')[0].strip()
                        fname = fname_part.split()[-1]  # 取最后一部分
                        
                        # 提取大小: Size: xxx bytes
                        size_part = line.split('Size:')[1].strip()
                        size_str = size_part.split()[0]  # 取数字部分
                        size = int(size_str)
                        
                        if fname.endswith('.bin'):
                            bin_files.append(fname)
                            file_sizes[fname] = size
                            print(f"[DEBUG] Found bin file: {fname}, size: {size}")
                    except Exception as e:
                        print(f"[DEBUG] Parse error for line: {repr(line)}, error: {e}")
                        continue
            
            self.photo_file_list = bin_files
            print(f"[DEBUG] Total bin files: {len(bin_files)}")
            
            # 在主线程更新列表
            self.root.after(0, lambda: self._update_photo_listbox())
            
            # 读取每个文件的数据
            total_files = len(bin_files)
            for i, fname in enumerate(bin_files):
                progress = (i / total_files) * 100 if total_files > 0 else 100
                self.root.after(0, lambda p=progress: self.photo_progress.config(value=p))
                
                file_size = file_sizes.get(fname, 0)
                
                # 发送cat命令读取文件
                self.serial_port.write(f'cat /{fname}\r\n'.encode())
                
                # 临时设置阻塞模式以确保读取完整数据
                old_timeout = self.serial_port.timeout
                self.serial_port.timeout = 1.0  # 1秒阻塞读取
                
                try:
                    # 读取响应前缀 (文本行)
                    prefix = self.serial_port.readline()
                    print(f"[DEBUG] Cat prefix for {fname}: {repr(prefix)}")
                    
                    # 直接读取指定大小的文件数据
                    data = self.serial_port.read(file_size)
                    print(f"[DEBUG] {fname}: expected {file_size}, got {len(data)} bytes")
                finally:
                    # 恢复原来的超时设置
                    self.serial_port.timeout = old_timeout
                
                # 根据文件大小解析数据 - 使用 >= 而不是 == 来允许少量多余数据
                if file_size == BIN_SIZE_32x32 and len(data) >= BIN_SIZE_32x32:
                    arr = struct.unpack('<1024H', data[:BIN_SIZE_32x32])
                    arr2d = [arr[i*32:(i+1)*32] for i in range(32)]
                    self.photo_bin_data[fname] = arr2d
                    self.photo_file_info[fname] = {'size': file_size, 'type': '32x32'}
                    print(f"[DEBUG] {fname}: parsed as 32x32 uint16")
                elif file_size == BIN_SIZE_24x32 and len(data) >= BIN_SIZE_24x32:
                    arr = struct.unpack('<768f', data[:BIN_SIZE_24x32])
                    arr2d = [arr[i*32:(i+1)*32] for i in range(24)]
                    self.photo_bin_data[fname] = arr2d
                    self.photo_file_info[fname] = {'size': file_size, 'type': '24x32'}
                    print(f"[DEBUG] {fname}: parsed as 24x32 float")
                elif file_size == BIN_SIZE_12x16 and len(data) >= BIN_SIZE_12x16:
                    arr = struct.unpack('<192f', data[:BIN_SIZE_12x16])
                    arr2d = [arr[i*16:(i+1)*16] for i in range(12)]
                    self.photo_bin_data[fname] = arr2d
                    self.photo_file_info[fname] = {'size': file_size, 'type': '12x16'}
                    print(f"[DEBUG] {fname}: parsed as 12x16 float")
                else:
                    print(f"[DEBUG] {fname}: Unknown format, data length {len(data)}")
            
            self.root.after(0, lambda: self.photo_progress.config(value=100))
            if len(bin_files) > 0:
                status_text = f"共 {len(bin_files)} 个文件"
                status_color = "green"
            else:
                status_text = "未找到 .bin 文件"
                status_color = "orange"
            self.root.after(0, lambda t=status_text, c=status_color: self.photo_status_label.config(
                text=t, fg=c))
            
        except Exception as e:
            self.root.after(0, lambda: self.photo_status_label.config(
                text=f"扫描失败: {str(e)}", fg="red"))
        finally:
            self.photo_scanning = False

    def _update_photo_listbox(self):
        """更新文件列表显示"""
        self.photo_listbox.delete(0, tk.END)
        for fname in self.photo_file_list:
            self.photo_listbox.insert(tk.END, fname)

    def on_photo_select(self, event):
        """选择文件时的回调"""
        sel = self.photo_listbox.curselection()
        if not sel:
            return
        
        fname = self.photo_listbox.get(sel[0])
        print(f"[DEBUG] Selected file: {fname}")
        self.photo_current_filename = fname
        arr2d = self.photo_bin_data.get(fname)
        print(f"[DEBUG] Data found: {arr2d is not None}")
        
        if arr2d:
            try:
                img = self.array_to_photo_image(arr2d)
                self.photo_current_image = img
                self.show_photo_image(img)
                print(f"[DEBUG] Image displayed successfully")
            except Exception as e:
                print(f"[DEBUG] Error displaying image: {e}")
                import traceback
                traceback.print_exc()
            
            # 更新文件信息
            info = self.photo_file_info.get(fname, {})
            info_text = f"文件名: {fname}\n"
            info_text += f"大小: {info.get('size', 0)} bytes\n"
            info_text += f"类型: {info.get('type', 'unknown')}"
            self.photo_file_info_label.config(text=info_text)
            
            # 启用保存按钮
            if self.connected:
                self.photo_save_img_btn.config(state=tk.NORMAL)
                self.photo_save_csv_btn.config(state=tk.NORMAL)
                self.photo_delete_btn.config(state=tk.NORMAL)

    def update_photo_colormap(self, event=None):
        """更新色表"""
        if self.photo_current_filename:
            arr2d = self.photo_bin_data.get(self.photo_current_filename)
            if arr2d:
                img = self.array_to_photo_image(arr2d)
                self.photo_current_image = img
                self.show_photo_image(img)

    def array_to_photo_image(self, arr2d):
        """将数组转换为图像"""
        # 找到最大最小值用于归一化
        min_val = min(min(row) for row in arr2d)
        max_val = max(max(row) for row in arr2d)
        range_val = max_val - min_val if max_val > min_val else 1
        
        # 获取原始尺寸
        height = len(arr2d)
        width = len(arr2d[0]) if arr2d else 0
        
        # 创建灰度图像
        img = Image.new('L', (width, height))
        pixels = []
        for row in arr2d:
            for val in row:
                norm_val = int(((val - min_val) / range_val * 179))
                pixels.append(max(0, min(179, norm_val)))
        img.putdata(pixels)
        
        # 放大到320x320
        img = img.resize((320, 320), Image.BILINEAR)
        
        # 获取选中的色表
        cmap_idx = self.photo_cmap_names.index(self.photo_cmap_var.get())
        cmap = self.cmaps[cmap_idx]
        
        # 应用色表
        colored = Image.new('RGB', (320, 320))
        colored_pixels = []
        grey_pixels = list(img.getdata())
        
        for grey in grey_pixels:
            idx = max(0, min(255, grey))
            colored_pixels.append(cmap[idx])
        
        colored.putdata(colored_pixels)
        return colored

    def show_photo_image(self, img):
        """在画布上显示图像"""
        self.photo_tk_img = ImageTk.PhotoImage(img)
        self.photo_canvas.delete('all')
        self.photo_canvas.create_image(160, 160, image=self.photo_tk_img)

    def save_photo_image(self):
        """保存图像为PNG"""
        if self.photo_current_image:
            path = filedialog.asksaveasfilename(
                defaultextension='.png',
                filetypes=[('PNG图片', '*.png')],
                initialfile=self.photo_current_filename.replace('.bin', '.png')
            )
            if path:
                self.photo_current_image.save(path)
                messagebox.showinfo('保存成功', f'图像已保存至:\n{path}')

    def save_photo_csv(self):
        """保存原始数据为CSV"""
        if self.photo_current_filename:
            arr2d = self.photo_bin_data.get(self.photo_current_filename)
            if arr2d:
                path = filedialog.asksaveasfilename(
                    defaultextension='.csv',
                    filetypes=[('CSV文件', '*.csv')],
                    initialfile=self.photo_current_filename.replace('.bin', '.csv')
                )
                if path:
                    with open(path, 'w', newline='') as f:
                        writer = csv.writer(f)
                        writer.writerows(arr2d)
                    messagebox.showinfo('保存成功', f'数据已保存至:\n{path}')

    def delete_photo_file(self):
        """删除选中的文件"""
        if not self.photo_current_filename:
            messagebox.showwarning('警告', '请先选择要删除的文件')
            return
        
        if not self.connected:
            messagebox.showerror('错误', '串口未连接')
            return
        
        if messagebox.askyesno('确认删除',
                               f'确定要删除文件 {self.photo_current_filename} 吗？\n此操作不可恢复！'):
            try:
                self.serial_port.write(f'rm /{self.photo_current_filename}\r\n'.encode())
                time.sleep(0.2)
                
                # 清除当前显示
                self.photo_current_filename = None
                self.photo_current_image = None
                self.photo_canvas.delete('all')
                self.photo_file_info_label.config(text="无")
                
                # 禁用按钮
                self.photo_save_img_btn.config(state=tk.DISABLED)
                self.photo_save_csv_btn.config(state=tk.DISABLED)
                self.photo_delete_btn.config(state=tk.DISABLED)
                
                # 重新扫描
                self.scan_photo_files()
            except Exception as e:
                messagebox.showerror('删除失败', str(e))

    def clear_all_photos(self):
        """一键删除全部文件"""
        if not self.connected:
            messagebox.showerror('错误', '串口未连接')
            return
        
        if messagebox.askyesno('确认操作', '确定要删除全部图片吗？此操作不可恢复！'):
            try:
                self.serial_port.write(b'clear_photos\r\n')
                time.sleep(0.3)
                
                # 清除显示和文件列表
                self.photo_current_filename = None
                self.photo_current_image = None
                self.photo_canvas.delete('all')
                self.photo_file_info_label.config(text="无")
                self.photo_listbox.delete(0, tk.END)
                
                # 禁用按钮
                self.photo_save_img_btn.config(state=tk.DISABLED)
                self.photo_save_csv_btn.config(state=tk.DISABLED)
                self.photo_delete_btn.config(state=tk.DISABLED)
                
                # 重新扫描
                self.scan_photo_files()
            except Exception as e:
                messagebox.showerror('操作失败', str(e))

    def start_bootloader(self):
        """启动bootloader"""
        if not self.connected:
            messagebox.showerror('错误', '串口未连接')
            return
        
        if messagebox.askyesno('确认操作', '确定要启动bootloader吗？'):
            try:
                self.serial_port.write(b'bootloader\r\n')
                messagebox.showinfo('已发送', 'bootloader命令已发送')
            except Exception as e:
                messagebox.showerror('操作失败', str(e))

    # ================= 热成像实时查看方法 =================
    def stream_start(self):
        """开始流式接收"""
        if not self.connected:
            return
        
        # 设置流传输模式标志，暂停日志输出
        self.stream_mode_active = True
        self.stream_is_streaming = True
        self.stream_frame_count = 0
        self.stream_receive_buffer = b''
        
        # 清空串口缓冲区，避免积压
        self.serial_port.reset_input_buffer()
        
        # 发送stream命令
        try:
            self.serial_port.write(b'stream\n')
        except Exception as e:
            print(f"启动流错误: {e}")
            self.stream_mode_active = False
            return
        
        # 启动接收线程（只接收数据，不喂狗）
        self.stream_thread = threading.Thread(target=self._stream_receive_thread, daemon=True)
        self.stream_thread.start()
        
        # 启动UI更新循环（渲染 + 喂狗）
        self._schedule_stream_ui_update()
        
        self.stream_status_label.config(text="状态: 接收中...", fg='blue')
        self.stream_start_btn.config(state='disabled')
        self.stream_stop_btn.config(state='normal')

    def stream_stop(self, from_disconnect=False):
        """停止流式接收 - 发送stop_stream命令，清空缓冲区
        
        Args:
            from_disconnect: 是否从disconnect调用，避免递归
        """
        # 1. 先标记停止
        self.stream_is_streaming = False
        self.stream_mode_active = False
        
        # 2. 发送停止流命令到下位机
        if self.connected and self.serial_port:
            try:
                self.serial_port.write(b'stop_stream\n')
                self.serial_port.flush()  # 确保命令发送出去
            except:
                pass
        
        # 3. 更新UI状态
        self.stream_status_label.config(text="状态: 停止中...", fg='orange')
        
        # 4. 等待流传输线程结束
        if self.stream_thread and self.stream_thread.is_alive():
            try:
                self.stream_thread.join(timeout=0.5)  # 等待最多500ms
            except:
                pass
        self.stream_thread = None
        
        # 5. 如果不是从disconnect调用的，才需要断开并重连
        if not from_disconnect and self.connected:
            saved_port = self.port_var.get()
            
            # 断开连接（彻底关闭串口）
            self.disconnect()
            
            # 6. 等待串口被系统释放后重新连接
            def reconnect():
                import time
                time.sleep(0.3)  # 额外等待300ms确保串口被释放
                
                if saved_port and saved_port != "无可用串口":
                    self.port_var.set(saved_port)
                    self.connect()
                self.stream_status_label.config(text="状态: 已停止", fg='green')
            
            self.root.after(800, reconnect)
        else:
            # 从disconnect调用，只更新状态
            self.stream_status_label.config(text="状态: 已停止", fg='green')
        
        # 7. 立即更新按钮状态
        self.stream_start_btn.config(state='normal')
        self.stream_stop_btn.config(state='disabled')

    def _stream_receive_thread(self):
        """后台接收线程 - 支持 Heimann 和 MLX 传感器"""
        buffer = b''
        # 设置短超时，避免阻塞
        old_timeout = None
        try:
            old_timeout = self.serial_port.timeout
            self.serial_port.timeout = 0.05  # 50ms超时
        except:
            pass
        
        try:
            while self.stream_is_streaming and self.connected and self.serial_port:
                try:
                    # 检查串口是否已断开
                    if not self.serial_port.is_open:
                        break
                    
                    # 使用短超时读取，避免阻塞
                    data = self.serial_port.read(1024)
                    if data:
                        buffer += data
                        
                        # 持续处理缓冲区中的帧
                        while True:
                            frame_processed, buffer = self._try_process_stream_frame(buffer)
                            if not frame_processed:
                                break
                except serial.SerialException:
                    # 串口异常（如设备被拔出）
                    print("串口异常: 设备可能已断开")
                    self.root.after(0, self._handle_stream_disconnect)
                    break
                except Exception as e:
                    print(f"接收错误: {e}")
                    pass
        finally:
            # 恢复超时设置
            if old_timeout is not None and self.serial_port:
                try:
                    self.serial_port.timeout = old_timeout
                except:
                    pass

    def _try_process_stream_frame(self, buffer):
        """
        尝试从缓冲区中检测并处理一帧数据
        返回: (是否成功处理, 更新后的缓冲区)
        """
        if len(buffer) < 5:
            return False, buffer
        
        # 检查帧类型 - 按优先级检查所有可能的帧头
        mlx40_pos = buffer.find(self.FRAME_MARKER_MLX40_BEGIN)
        mlx41_pos = buffer.find(self.FRAME_MARKER_MLX41_BEGIN)
        heimann_pos = buffer.find(b'BEGIN')
        
        # 找到最早出现的有效帧头
        valid_positions = []
        if mlx40_pos != -1:
            valid_positions.append((mlx40_pos, 'mlx40'))
        if mlx41_pos != -1:
            valid_positions.append((mlx41_pos, 'mlx41'))
        if heimann_pos != -1:
            valid_positions.append((heimann_pos, 'heimann'))
        
        if not valid_positions:
            # 没有找到任何有效帧头，保留最后几个字节（防止帧头被分割）
            buffer = buffer[-10:] if len(buffer) > 10 else buffer
            return False, buffer
        
        # 按位置排序，取第一个
        valid_positions.sort(key=lambda x: x[0])
        frame_pos, frame_type = valid_positions[0]
        
        # 丢弃帧头之前的数据
        if frame_pos > 0:
            buffer = buffer[frame_pos:]
        
        # 根据帧类型处理
        if frame_type == 'mlx40':
            return self._process_mlx40_frame(buffer)
        elif frame_type == 'mlx41':
            return self._process_mlx41_frame(buffer)
        else:  # heimann
            return self._process_heimann_frame(buffer)

    def _process_heimann_frame(self, buffer):
        """处理 Heimann 32x32 帧"""
        if len(buffer) < self.STREAM_TOTAL_FRAME_SIZE:
            return False, buffer
        
        end_pos = 5 + 4 + self.STREAM_FRAME_SIZE
        if buffer[end_pos:end_pos + 3] == b'END':
            self._parse_stream_frame(buffer[5:end_pos])
            buffer = buffer[self.STREAM_TOTAL_FRAME_SIZE:]
            return True, buffer
        else:
            buffer = buffer[1:]
            return False, buffer

    def _process_mlx40_frame(self, buffer):
        """处理 MLX90640 32x24 帧"""
        if len(buffer) < self.MLX40_TOTAL_FRAME_SIZE:
            return False, buffer
        
        end_pos = self.MLX40_HEADER_SIZE + self.MLX40_META_SIZE + self.MLX40_FRAME_SIZE
        if buffer[end_pos:end_pos + self.MLX40_FOOTER_SIZE] == self.FRAME_MARKER_MLX40_END:
            self._parse_mlx40_frame(buffer[self.MLX40_HEADER_SIZE:end_pos])
            buffer = buffer[self.MLX40_TOTAL_FRAME_SIZE:]
            return True, buffer
        else:
            buffer = buffer[1:]
            return False, buffer

    def _process_mlx41_frame(self, buffer):
        """处理 MLX90641 16x12 帧"""
        if len(buffer) < self.MLX41_TOTAL_FRAME_SIZE:
            return False, buffer
        
        end_pos = self.MLX41_HEADER_SIZE + self.MLX41_META_SIZE + self.MLX41_FRAME_SIZE
        if buffer[end_pos:end_pos + self.MLX41_FOOTER_SIZE] == self.FRAME_MARKER_MLX41_END:
            self._parse_mlx41_frame(buffer[self.MLX41_HEADER_SIZE:end_pos])
            buffer = buffer[self.MLX41_TOTAL_FRAME_SIZE:]
            return True, buffer
        else:
            buffer = buffer[1:]
            return False, buffer

    def _handle_stream_disconnect(self):
        """处理串口意外断开"""
        print("串口已断开")
        self.stream_is_streaming = False
        self.stream_mode_active = False
        
        # 尝试关闭串口（忽略错误）
        if self.serial_port:
            try:
                self.serial_port.close()
            except Exception:
                pass
            self.serial_port = None
        
        self.connected = False
        
        # 更新UI状态
        self.conn_btn.config(text="连接", bg="#4CAF50")
        self.status_label.config(text="未连接", fg="red")
        self.port_info_label.config(text="")
        self.stream_status_label.config(text="状态: 串口已断开", fg='red')
        self.stream_start_btn.config(state='disabled')
        self.stream_stop_btn.config(state='disabled')

    def _parse_stream_frame(self, data):
        """解析 Heimann 32x32 帧数据"""
        try:
            # 首次检测到海曼传感器，自动勾选水平翻转，取消垂直翻转
            if not self.stream_sensor_type_detected:
                self.stream_sensor_type_detected = True
                self.root.after(0, lambda: self._auto_set_sensor_flip('heimann'))
            
            t_max_raw = struct.unpack('<H', data[0:2])[0]
            t_min_raw = struct.unpack('<H', data[2:4])[0]
            
            t_max = t_max_raw * 0.1 - 273.15
            t_min = t_min_raw * 0.1 - 273.15
            
            pixel_data = data[4:]
            pixels = struct.unpack('<' + 'H' * self.STREAM_PIXEL_COUNT, pixel_data)
            
            temp_matrix = []
            for y in range(self.STREAM_FRAME_HEIGHT):
                row = []
                for x in range(self.STREAM_FRAME_WIDTH):
                    idx = y * self.STREAM_FRAME_WIDTH + x
                    temp = pixels[idx] * 0.1 - 273.15
                    row.append(temp)
                temp_matrix.append(row)
            
            self.stream_current_frame = temp_matrix
            self.stream_current_tmax = t_max
            self.stream_current_tmin = t_min
        except Exception as e:
            print(f"解析 Heimann 帧错误: {e}")

    def _parse_mlx40_frame(self, data):
        """解析 MLX90640 32x24 帧数据 (float格式)"""
        try:
            # 首次检测到 MLX 传感器，自动勾选垂直翻转，取消水平翻转
            if not self.stream_sensor_type_detected:
                self.stream_sensor_type_detected = True
                self.root.after(0, lambda: self._auto_set_sensor_flip('mlx'))
            
            # 解析 T_max 和 T_min (小端 float)
            t_max = struct.unpack('<f', data[0:4])[0]
            t_min = struct.unpack('<f', data[4:8])[0]
            
            # 解析像素数据 (float数组)
            pixel_data = data[8:]
            pixels = struct.unpack('<' + 'f' * self.MLX40_PIXEL_COUNT, pixel_data)
            
            # 构建32x24温度矩阵 (°C)
            temp_matrix = []
            for y in range(self.MLX40_FRAME_HEIGHT):
                row = []
                for x in range(self.MLX40_FRAME_WIDTH):
                    idx = y * self.MLX40_FRAME_WIDTH + x
                    row.append(pixels[idx])
                temp_matrix.append(row)
            
            self.stream_current_frame = temp_matrix
            self.stream_current_tmax = t_max
            self.stream_current_tmin = t_min
        except Exception as e:
            print(f"解析 MLX90640 帧错误: {e}")

    def _parse_mlx41_frame(self, data):
        """解析 MLX90641 16x12 帧数据 (float格式)"""
        try:
            # 首次检测到 MLX 传感器，自动勾选垂直翻转，取消水平翻转
            if not self.stream_sensor_type_detected:
                self.stream_sensor_type_detected = True
                self.root.after(0, lambda: self._auto_set_sensor_flip('mlx'))
            
            # 解析 T_max 和 T_min (小端 float)
            t_max = struct.unpack('<f', data[0:4])[0]
            t_min = struct.unpack('<f', data[4:8])[0]
            
            # 解析像素数据 (float数组)
            pixel_data = data[8:]
            pixels = struct.unpack('<' + 'f' * self.MLX41_PIXEL_COUNT, pixel_data)
            
            # 构建16x12温度矩阵 (°C)
            temp_matrix = []
            for y in range(self.MLX41_FRAME_HEIGHT):
                row = []
                for x in range(self.MLX41_FRAME_WIDTH):
                    idx = y * self.MLX41_FRAME_WIDTH + x
                    row.append(pixels[idx])
                temp_matrix.append(row)
            
            self.stream_current_frame = temp_matrix
            self.stream_current_tmax = t_max
            self.stream_current_tmin = t_min
        except Exception as e:
            print(f"解析 MLX90641 帧错误: {e}")

    def _auto_set_sensor_flip(self, sensor_type):
        """根据传感器类型自动设置翻转
        sensor_type: 'heimann' 或 'mlx'
        """
        if sensor_type == 'heimann':
            # 海曼传感器：水平翻转=勾选，垂直翻转=不勾选
            if not self.stream_hflip_var.get():
                self.stream_hflip_var.set(True)
                self.stream_hflip = True
            if self.stream_vflip_var.get():
                self.stream_vflip_var.set(False)
                self.stream_vflip = False
            print("[Heimann] 检测到海曼传感器，已自动启用水平翻转")
        elif sensor_type == 'mlx':
            # MLX传感器：水平翻转=不勾选，垂直翻转=勾选
            if self.stream_hflip_var.get():
                self.stream_hflip_var.set(False)
                self.stream_hflip = False
            if not self.stream_vflip_var.get():
                self.stream_vflip_var.set(True)
                self.stream_vflip = True
            print("[MLX] 检测到 MLX 传感器，已自动启用垂直翻转")
        
        # 刷新显示
        if self.stream_current_frame is not None:
            self._update_stream_display()

    def _schedule_stream_ui_update(self):
        """UI更新循环 - 每50ms渲染一次，每10次（500ms）喂一次狗"""
        if not self.stream_is_streaming or not self.connected:
            return
        
        try:
            # 渲染图像
            self._update_stream_display()
            
            # 喂狗（每10帧约500ms）
            self.stream_frame_count += 1
            if self.stream_frame_count >= 10:
                self.stream_frame_count = 0
                if self.serial_port:
                    try:
                        self.serial_port.write(b'stream\n')
                    except:
                        pass
        except Exception as e:
            print(f"UI更新错误: {e}")
        
        # 继续调度下一次更新
        self.root.after(50, self._schedule_stream_ui_update)

    def _update_stream_display(self):
        """更新显示"""
        if self.stream_current_frame is None:
            return
        
        try:
            t_min = self.stream_current_tmin if self.stream_current_tmin is not None else 20
            t_max = self.stream_current_tmax if self.stream_current_tmax is not None else 40
            
            if t_max - t_min < 5:
                center = (t_max + t_min) / 2
                t_min = center - 2.5
                t_max = center + 2.5
            
            canvas_width = self.stream_canvas.winfo_width()
            canvas_height = self.stream_canvas.winfo_height()
            
            img = self._create_stream_thermal_image(
                self.stream_current_frame, t_min, t_max, canvas_width, canvas_height)
            self.stream_last_image = img.copy()
            
            self.stream_display_image = ImageTk.PhotoImage(img)
            
            if hasattr(self, 'stream_canvas_image_id') and self.stream_canvas_image_id:
                self.stream_canvas.itemconfig(self.stream_canvas_image_id, 
                                              image=self.stream_display_image)
                self.stream_canvas.coords(self.stream_canvas_image_id, 0, 0)
            else:
                self.stream_canvas_image_id = self.stream_canvas.create_image(
                    0, 0, anchor='nw', image=self.stream_display_image)
            
            self.stream_tmax_label.config(text=f"最高温: {self.stream_current_tmax:.1f}°C")
            self.stream_tmin_label.config(text=f"最低温: {self.stream_current_tmin:.1f}°C")
            
            # 动态计算中心点温度（考虑旋转）
            frame_height = len(self.stream_current_frame)
            frame_width = len(self.stream_current_frame[0]) if frame_height > 0 else 0
            
            # 计算中心坐标（考虑旋转）
            if self.stream_rotation == 0 or self.stream_rotation == 180:
                center_y = frame_height // 2
                center_x = frame_width // 2
            else:  # 90 or 270度，宽高互换
                center_y = frame_width // 2
                center_x = frame_height // 2
            
            # 确保坐标在有效范围内
            center_x = min(center_x, frame_width - 1)
            center_y = min(center_y, frame_height - 1)
            
            center_temp = self.stream_current_frame[center_y][center_x]
            self.stream_tcenter_label.config(text=f"中心温: {center_temp:.1f}°C")
            
            self._update_stream_mouse_temp_display()
        except Exception as e:
            print(f"更新显示错误: {e}")

    def _on_stream_mouse_move(self, event):
        """鼠标移动事件处理"""
        self.stream_mouse_x = event.x
        self.stream_mouse_y = event.y
        self.stream_mouse_in_canvas = True
        self._update_stream_mouse_temp_display()

    def _on_stream_mouse_leave(self, event):
        """鼠标离开图像区域"""
        self.stream_mouse_in_canvas = False
        self.stream_tmouse_label.config(text="鼠标位置: --°C")

    def _update_stream_mouse_temp_display(self):
        """更新鼠标位置温度显示 - 支持动态分辨率、旋转和翻转"""
        if self.stream_current_frame is None or not self.stream_mouse_in_canvas:
            return
        
        try:
            canvas_width = self.stream_canvas.winfo_width()
            canvas_height = self.stream_canvas.winfo_height()
            
            if canvas_width <= 1 or canvas_height <= 1:
                return
            
            # 获取当前帧的实际分辨率
            frame_height = len(self.stream_current_frame)
            frame_width = len(self.stream_current_frame[0]) if frame_height > 0 else 0
            
            # 将Canvas坐标映射到当前帧像素坐标
            x = self.stream_mouse_x * frame_width / canvas_width
            y = self.stream_mouse_y * frame_height / canvas_height
            
            # 先应用翻转（在旋转之前）
            if self.stream_hflip:
                x = frame_width - 1 - x
            if self.stream_vflip:
                y = frame_height - 1 - y
            
            # 再根据旋转角度调整坐标
            if self.stream_rotation == 0:
                pixel_x, pixel_y = int(x), int(y)
            elif self.stream_rotation == 90:
                pixel_x, pixel_y = int(y), int(frame_width - 1 - x)
            elif self.stream_rotation == 180:
                pixel_x, pixel_y = int(frame_width - 1 - x), int(frame_height - 1 - y)
            elif self.stream_rotation == 270:
                pixel_x, pixel_y = int(frame_height - 1 - y), int(x)
            else:
                pixel_x, pixel_y = int(x), int(y)
            
            # 边界检查
            if 0 <= pixel_x < frame_width and 0 <= pixel_y < frame_height:
                temp = self.stream_current_frame[pixel_y][pixel_x]
                self.stream_tmouse_label.config(
                    text=f"鼠标位置: ({pixel_x:2d},{pixel_y:2d}) {temp:.1f}°C")
            else:
                self.stream_tmouse_label.config(text="鼠标位置: --°C (outside)")
        except Exception as e:
            print(f"更新鼠标温度显示错误: {e}")

    def _on_stream_canvas_resize(self, event):
        """Canvas尺寸变化时重新调整图像"""
        if self.stream_current_frame is not None:
            try:
                new_width = event.width
                new_height = event.height
                
                t_min = self.stream_current_tmin if self.stream_current_tmin is not None else 20
                t_max = self.stream_current_tmax if self.stream_current_tmax is not None else 40
                
                if t_max - t_min < 5:
                    center = (t_max + t_min) / 2
                    t_min = center - 2.5
                    t_max = center + 2.5
                
                img = self._create_stream_thermal_image(
                    self.stream_current_frame, t_min, t_max, new_width, new_height)
                self.stream_last_image = img.copy()
                self.stream_display_image = ImageTk.PhotoImage(img)
                
                if hasattr(self, 'stream_canvas_image_id') and self.stream_canvas_image_id:
                    self.stream_canvas.itemconfig(self.stream_canvas_image_id, 
                                                  image=self.stream_display_image)
                else:
                    self.stream_canvas_image_id = self.stream_canvas.create_image(
                        0, 0, anchor='nw', image=self.stream_display_image)
            except Exception as e:
                print(f"调整图像大小错误: {e}")

    def stream_single_capture(self):
        """单次捕获 (使用getmat命令)"""
        if not self.connected:
            return
        
        try:
            self.stream_status_label.config(text="状态: 单次捕获...", fg='blue')
            
            # 临时设置阻塞模式
            old_timeout = self.serial_port.timeout
            self.serial_port.timeout = 1.0
            
            try:
                self.serial_port.reset_input_buffer()
                self.send_command("getmat", add_crlf=True)
                time.sleep(0.3)
                
                raw_data = self.serial_port.read(self.STREAM_FRAME_SIZE)
                
                if len(raw_data) == self.STREAM_FRAME_SIZE:
                    pixels = struct.unpack('<' + 'H' * self.STREAM_PIXEL_COUNT, raw_data)
                    
                    temp_matrix = []
                    t_min = float('inf')
                    t_max = float('-inf')
                    
                    for y in range(self.STREAM_FRAME_HEIGHT):
                        row = []
                        for x in range(self.STREAM_FRAME_WIDTH):
                            idx = y * self.STREAM_FRAME_WIDTH + x
                            temp = pixels[idx] * 0.1 - 273.15
                            row.append(temp)
                            t_min = min(t_min, temp)
                            t_max = max(t_max, temp)
                        temp_matrix.append(row)
                    
                    self.stream_current_frame = temp_matrix
                    self.stream_current_tmin = t_min
                    self.stream_current_tmax = t_max
                    
                    # 更新显示
                    t_min = self.stream_current_tmin
                    t_max = self.stream_current_tmax
                    
                    if t_max - t_min < 5:
                        center = (t_max + t_min) / 2
                        t_min = center - 2.5
                        t_max = center + 2.5
                    
                    canvas_width = self.stream_canvas.winfo_width()
                    canvas_height = self.stream_canvas.winfo_height()
                    
                    img = self._create_stream_thermal_image(
                        self.stream_current_frame, t_min, t_max, canvas_width, canvas_height)
                    self.stream_last_image = img.copy()
                    
                    self.stream_display_image = ImageTk.PhotoImage(img)
                    
                    if hasattr(self, 'stream_canvas_image_id') and self.stream_canvas_image_id:
                        self.stream_canvas.itemconfig(self.stream_canvas_image_id, 
                                                      image=self.stream_display_image)
                    else:
                        self.stream_canvas_image_id = self.stream_canvas.create_image(
                            0, 0, anchor='nw', image=self.stream_display_image)
                    
                    self.stream_tmax_label.config(text=f"最高温: {self.stream_current_tmax:.1f}°C")
                    self.stream_tmin_label.config(text=f"最低温: {self.stream_current_tmin:.1f}°C")
                    center_temp = self.stream_current_frame[15][15]
                    self.stream_tcenter_label.config(text=f"中心温: {center_temp:.1f}°C")
                    
                    self.stream_status_label.config(text="状态: 捕获完成", fg='green')
                else:
                    self.stream_status_label.config(
                        text=f"数据错误: {len(raw_data)}/{self.STREAM_FRAME_SIZE}", fg='red')
            finally:
                self.serial_port.timeout = old_timeout
                
        except Exception as e:
            self.stream_status_label.config(text=f"捕获错误: {str(e)}", fg='red')

    def stream_save_image(self):
        """保存当前图像和数据"""
        if self.stream_last_image is None and self.stream_current_frame is None:
            self.stream_status_label.config(text="没有可保存的图像", fg='red')
            return
        
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            
            if self.stream_last_image:
                img_filename = f"thermal_{timestamp}.png"
                self.stream_last_image.save(img_filename)
                print(f"图像已保存: {img_filename}")
            
            if self.stream_current_frame:
                csv_filename = f"thermal_{timestamp}.csv"
                with open(csv_filename, 'w', newline='') as f:
                    writer = csv.writer(f)
                    for row in self.stream_current_frame:
                        writer.writerow([f"{t:.2f}" for t in row])
                print(f"数据已保存: {csv_filename}")
            
            self.stream_status_label.config(text=f"已保存 {timestamp}", fg='green')
        except Exception as e:
            self.stream_status_label.config(text=f"保存错误: {str(e)}", fg='red')

    def on_closing(self):
        """关闭窗口"""
        self.stream_stop()
        if self.connected:
            self.disconnect()
        self.root.destroy()


def main():
    root = tk.Tk()
    app = UnifiedTool(root)
    root.protocol("WM_DELETE_WINDOW", app.on_closing)
    root.mainloop()


if __name__ == "__main__":
    main()
