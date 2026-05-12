#!/usr/bin/env python3
"""
智能避震器 — 测试数据分析工具
用于分析从小程序导出的原始 IMU 数据 CSV 文件

用法:
  python test_analysis.py load <raw_csv>
  python test_analysis.py detect <raw_csv>
  python test_analysis.py analyze <raw_csv> [--serve N] [--output DIR]
  python test_analysis.py batch <raw_csv> [--annotations ANN_CSV] [--output DIR]

依赖:
  pip install numpy matplotlib pandas
"""

import sys
import os
import csv
import math
import argparse
from pathlib import Path

import numpy as np
import matplotlib.pyplot as plt
import matplotlib
import pandas as pd

# ─── 中文字体支持 ─────────────────────────────────────────
matplotlib.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
matplotlib.rcParams['axes.unicode_minus'] = False

# ─── 传感器参数 ───────────────────────────────────────────
GYRO_SENSITIVITY = 0.140          # dps/LSB (LSM6DSVTR ±4000dps)
ACCEL_SENSITIVITY = 0.000488      # g/LSB (LSM6DSVTR ±16g)
DEG_TO_RAD = math.pi / 180.0
DEFAULT_RADIUS = 0.30             # m, 等效旋转半径

# ─── 检测参数 ─────────────────────────────────────────────
SWING_THRESHOLD = 5.0             # rad/s, 挥拍起始阈值
SWING_END_THRESHOLD = 3.0         # rad/s, 挥拍结束阈值
PEAK_DROP_RATIO = 0.40            # 峰值下降 40% 判定击球
MIN_SPEED_KMH = 40.0             # 最低速度过滤
SWING_TIMEOUT_MS = 2000           # 挥拍超时
COOLDOWN_MS = 3000                # 冷却时间
PRE_BUFFER_MS = 500               # 预缓冲
POST_BUFFER_MS = 200              # 后缓冲
MEDIAN_WINDOW = 3                 # v1.1.1 中位数滤波窗口
PEAK_CONFIRM_FRAMES = 3           # v1.1.1 峰值确认帧数

# ─── 掉拍头参数 ───────────────────────────────────────────
DROP_THRESHOLD = 3.0              # rad/s, 掉拍头反转判定阈值


# ═══════════════════════════════════════════════════════════
#  数据加载
# ═══════════════════════════════════════════════════════════

def load_raw_csv(filepath):
    """加载小程序导出的原始数据 CSV 文件。

    CSV 格式预期列: t, gx, gy, gz, ax, ay, az (raw int16 values)

    Returns:
        DataFrame with columns: t(ms), gx, gy, gz, ax, ay, az (raw)
        plus computed physical columns
    """
    filepath = Path(filepath)
    if not filepath.exists():
        print(f"错误: 文件不存在: {filepath}")
        sys.exit(1)

    df = pd.read_csv(filepath)

    # 兼容不同列名格式
    expected_cols = ['t', 'gx', 'gy', 'gz', 'ax', 'ay', 'az']
    # 常见别名映射
    aliases = {
        'time_ms': 't', 'time': 't', 'timestamp': 't',
    }
    col_map = {}
    for col in df.columns:
        col_lower = col.strip().lower()
        if col_lower in aliases:
            col_map[col] = aliases[col_lower]
        else:
            for exp in expected_cols:
                if col_lower == exp:
                    col_map[col] = exp
    if col_map:
        df = df.rename(columns=col_map)

    for col in expected_cols:
        if col not in df.columns:
            print(f"错误: CSV 中缺少列 '{col}'")
            print(f"现有列: {list(df.columns)}")
            sys.exit(1)

    # 转换为物理量
    df['omega_x'] = df['gx'] * GYRO_SENSITIVITY * DEG_TO_RAD   # rad/s
    df['omega_y'] = df['gy'] * GYRO_SENSITIVITY * DEG_TO_RAD
    df['omega_z'] = df['gz'] * GYRO_SENSITIVITY * DEG_TO_RAD
    df['omega_yz'] = np.sqrt(df['omega_y']**2 + df['omega_z']**2)
    df['omega_total'] = np.sqrt(df['omega_x']**2 + df['omega_y']**2 + df['omega_z']**2)
    df['accel_x'] = df['ax'] * ACCEL_SENSITIVITY    # g
    df['accel_y'] = df['ay'] * ACCEL_SENSITIVITY
    df['accel_z'] = df['az'] * ACCEL_SENSITIVITY

    return df


# ═══════════════════════════════════════════════════════════
#  挥拍/发球检测
# ═══════════════════════════════════════════════════════════

def detect_serves(df):
    """检测数据中的所有发球/击球。

    使用与小程序相同的状态机逻辑 (v1.1.1):
    IDLE → SWING (ω > threshold) → HIT (smoothed ω drops 20% for N frames) → COOLDOWN → IDLE

    v1.1.1 改进：
    - 中位数滤波消除单帧噪声尖峰
    - 峰值确认窗口：需要连续 N 帧下降才确认击球

    Returns:
        list of dict, 每个dict包含:
        - start_idx, end_idx: 挥拍波形的起止索引 (含预/后缓冲)
        - peak_idx: ωyz 峰值所在索引
        - peak_omega_yz: 峰值 ωyz (rad/s)
        - speed_kmh: 拍头速度 (km/h)
        - swing_start_idx: 挥拍起始索引 (ω > threshold)
        - hit_idx: 击球确认索引 (ω drop detected)
    """
    timestamps = df['t'].values
    omega_yz = df['omega_yz'].values
    n = len(df)

    # v1.1.1 对 omega_yz 应用中位数滤波
    omega_yz_smooth = pd.Series(omega_yz).rolling(
        MEDIAN_WINDOW, center=True, min_periods=1).median().values

    serves = []
    state = 'IDLE'
    swing_start_idx = -1
    peak_omega = 0.0
    peak_idx = -1
    cooldown_start_t = 0
    drop_confirm_count = 0

    for i in range(n):
        t = timestamps[i]
        w = omega_yz_smooth[i]

        if state == 'IDLE':
            if w >= SWING_THRESHOLD:
                state = 'SWING'
                swing_start_idx = i
                peak_omega = w
                peak_idx = i
                drop_confirm_count = 0

        elif state == 'SWING':
            if w > peak_omega:
                peak_omega = w
                peak_idx = i
                drop_confirm_count = 0
                continue

            if peak_omega > 0 and (peak_omega - w) / peak_omega >= PEAK_DROP_RATIO:
                drop_confirm_count += 1
                if drop_confirm_count < PEAK_CONFIRM_FRAMES:
                    continue
            else:
                drop_confirm_count = 0
                if t - timestamps[swing_start_idx] > SWING_TIMEOUT_MS:
                    state = 'IDLE'
                continue

            if drop_confirm_count >= PEAK_CONFIRM_FRAMES:
                # 击球确认
                speed_ms = peak_omega * DEFAULT_RADIUS
                speed_kmh = speed_ms * 3.6

                if speed_kmh >= MIN_SPEED_KMH:
                    # 确定波形范围 (含预缓冲和后缓冲)
                    swing_start_t = timestamps[swing_start_idx]
                    pre_start_t = swing_start_t - PRE_BUFFER_MS
                    post_end_t = t + POST_BUFFER_MS

                    start_idx = max(0, np.searchsorted(timestamps, pre_start_t, side='left'))
                    end_idx = min(n - 1, np.searchsorted(timestamps, post_end_t, side='right') - 1)

                    serves.append({
                        'start_idx': start_idx,
                        'end_idx': end_idx,
                        'swing_start_idx': swing_start_idx,
                        'peak_idx': peak_idx,
                        'hit_idx': i,
                        'peak_omega_yz': peak_omega,
                        'speed_ms': speed_ms,
                        'speed_kmh': speed_kmh,
                        'peak_time_ms': timestamps[peak_idx],
                        'swing_start_time_ms': timestamps[swing_start_idx],
                    })

                state = 'COOLDOWN'
                cooldown_start_t = t

            elif t - timestamps[swing_start_idx] > SWING_TIMEOUT_MS:
                state = 'IDLE'

        elif state == 'COOLDOWN':
            if t - cooldown_start_t >= COOLDOWN_MS:
                state = 'IDLE'

    return serves


# ═══════════════════════════════════════════════════════════
#  单次发球分析
# ═══════════════════════════════════════════════════════════

def analyze_serve(df, serve_info):
    """对单次发球进行详细分析。

    Returns:
        dict with all computed metrics
    """
    s = serve_info['start_idx']
    e = serve_info['end_idx']
    peak_i = serve_info['peak_idx']
    swing_start_i = serve_info['swing_start_idx']

    segment = df.iloc[s:e+1].copy()
    t = segment['t'].values
    wx = segment['omega_x'].values
    wy = segment['omega_y'].values
    wz = segment['omega_z'].values
    w_yz = segment['omega_yz'].values

    # 相对时间 (以击球峰值为 0)
    t_peak = df['t'].iloc[peak_i]
    t_rel = t - t_peak

    results = {
        'speed_kmh': serve_info['speed_kmh'],
        'peak_omega_yz': serve_info['peak_omega_yz'],
    }

    # ─── 掉拍头检测 ─────────────────────────────────────
    # 在 swing_start 到 peak 之间的 wy 中寻找符号反转
    swing_local_start = swing_start_i - s
    peak_local = peak_i - s

    if swing_local_start >= 0 and peak_local > swing_local_start:
        wy_swing = wy[swing_local_start:peak_local+1]
        t_swing = t[swing_local_start:peak_local+1]

        # 寻找 wy 的最小值（最大负值方向）和最大值
        min_wy = np.min(wy_swing)
        max_wy = np.max(wy_swing)
        min_idx_local = np.argmin(wy_swing)
        max_idx_local = np.argmax(wy_swing)

        # 判定掉拍头: 是否有明显的负值 → 正值的反转
        # (或正→负, 取决于坐标约定; 这里检测任意方向的大幅反转)
        reversal_range = max_wy - min_wy
        has_reversal = reversal_range > DROP_THRESHOLD * 2  # 反转幅度超过阈值的两倍

        if has_reversal:
            # 确定反转方向: 先负后正 vs 先正后负
            if min_idx_local < max_idx_local:
                # 先达到最小值（掉拍头向后）再达到最大值（向前加速）
                drop_amplitude = abs(min_wy)
                drop_time_ms = t_swing[max_idx_local] - t_swing[min_idx_local]
                drop_peak_t = t_swing[min_idx_local]
            else:
                # 反向
                drop_amplitude = abs(max_wy)
                drop_time_ms = t_swing[min_idx_local] - t_swing[max_idx_local]
                drop_peak_t = t_swing[max_idx_local]

            # 掉拍头到击球时间
            drop_to_contact_ms = t_peak - drop_peak_t

            results['has_racket_drop'] = drop_amplitude > DROP_THRESHOLD
            results['drop_amplitude'] = round(drop_amplitude, 2)
            results['drop_to_contact_ms'] = round(drop_to_contact_ms, 1)
            results['wy_reversal_range'] = round(reversal_range, 2)
        else:
            results['has_racket_drop'] = False
            results['drop_amplitude'] = 0.0
            results['drop_to_contact_ms'] = 0.0
            results['wy_reversal_range'] = round(reversal_range, 2)
    else:
        results['has_racket_drop'] = None
        results['drop_amplitude'] = None
        results['drop_to_contact_ms'] = None

    # ─── 长轴旋转 (内旋) 分析 ─────────────────────────
    if swing_local_start >= 0 and peak_local > swing_local_start:
        wx_swing = wx[swing_local_start:peak_local+1]
        wy_swing_full = wy[swing_local_start:peak_local+1]
        wz_swing = wz[swing_local_start:peak_local+1]

        # 能量占比法
        energy_x = np.sum(wx_swing ** 2)
        energy_total = np.sum(wx_swing**2 + wy_swing_full**2 + wz_swing**2)
        if energy_total > 0:
            axial_ratio = (energy_x / energy_total) * 100.0
        else:
            axial_ratio = 0.0

        peak_axial = np.max(np.abs(wx_swing))

        results['axial_rotation_ratio'] = round(axial_ratio, 1)
        results['peak_axial_rotation'] = round(peak_axial, 2)
    else:
        results['axial_rotation_ratio'] = None
        results['peak_axial_rotation'] = None

    # ─── 挥拍节奏分析 ────────────────────────────────────
    if swing_local_start >= 0 and peak_local > swing_local_start:
        t_swing_start = t[swing_local_start]
        t_swing_peak = t[peak_local]
        swing_duration = t_swing_peak - t_swing_start

        if swing_duration > 0:
            # 峰值时序位置
            peak_timing = ((t_swing_peak - t_swing_start) /
                          max(swing_duration, 1)) * 100.0
            results['peak_timing_position'] = round(peak_timing, 1)

            # 鞭打指数
            if results.get('has_racket_drop') and results.get('drop_to_contact_ms', 0) > 0:
                whip_index = serve_info['peak_omega_yz'] / (results['drop_to_contact_ms'] / 1000.0)
                results['whip_index'] = round(whip_index, 1)
            else:
                results['whip_index'] = None

            # 加速类型分析 (基于 ω_yz 曲线的二阶导数)
            w_yz_swing = w_yz[swing_local_start:peak_local+1]
            if len(w_yz_swing) >= 5:
                # 取后半段的二阶导数
                half = len(w_yz_swing) // 2
                second_half = w_yz_swing[half:]
                if len(second_half) >= 3:
                    d2 = np.diff(second_half, n=2)
                    pos_ratio = np.sum(d2 > 0) / max(len(d2), 1)
                    if pos_ratio > 0.6:
                        results['acceleration_type'] = 'exponential'  # 指数型加速
                    elif pos_ratio > 0.3:
                        results['acceleration_type'] = 'linear'       # 线性加速
                    else:
                        results['acceleration_type'] = 'decelerating' # 减速加速
                else:
                    results['acceleration_type'] = 'insufficient_data'
            else:
                results['acceleration_type'] = 'insufficient_data'
        else:
            results['peak_timing_position'] = None
            results['whip_index'] = None
            results['acceleration_type'] = None

    # ─── 基本统计 ──────────────────────────────────────
    results['peak_omega_x'] = round(np.max(np.abs(wx)), 2)
    results['peak_omega_y'] = round(np.max(np.abs(wy)), 2)
    results['peak_omega_z'] = round(np.max(np.abs(wz)), 2)
    results['swing_duration_ms'] = round(t[peak_local] - t[swing_local_start], 1) if swing_local_start >= 0 else None
    results['waveform_duration_ms'] = round(t[-1] - t[0], 1)
    results['sample_count'] = len(segment)

    return results


# ═══════════════════════════════════════════════════════════
#  可视化
# ═══════════════════════════════════════════════════════════

def plot_serve_waveform(df, serve_info, serve_index, output_dir=None):
    """绘制单次发球的波形图。"""
    s = serve_info['start_idx']
    e = serve_info['end_idx']
    peak_i = serve_info['peak_idx']
    swing_start_i = serve_info['swing_start_idx']

    segment = df.iloc[s:e+1]
    t_peak = df['t'].iloc[peak_i]
    t_rel = (segment['t'].values - t_peak) / 1.0  # ms, 以击球为0

    fig, axes = plt.subplots(2, 1, figsize=(14, 8), sharex=True)

    # ─── 上图: 角速度 ────────────────────────────────────
    ax1 = axes[0]
    ax1.plot(t_rel, segment['omega_yz'].values, 'b-', linewidth=2, label='ωyz (拍头速度分量)')
    ax1.plot(t_rel, np.abs(segment['omega_x'].values), 'r-', linewidth=1.5, label='|ωx| (长轴旋转/内旋)')
    ax1.plot(t_rel, segment['omega_y'].values, 'g--', linewidth=1, alpha=0.6, label='ωy (掉拍头分量)')

    # 标注击球峰值
    ax1.axvline(x=0, color='k', linestyle='--', alpha=0.5, label='击球时刻')
    ax1.plot(0, serve_info['peak_omega_yz'], 'r^', markersize=12, zorder=5)
    ax1.annotate(f'峰值 {serve_info["peak_omega_yz"]:.1f} rad/s',
                xy=(0, serve_info['peak_omega_yz']),
                xytext=(50, serve_info['peak_omega_yz'] + 2),
                fontsize=9)

    # 标注挥拍起始
    swing_t = df['t'].iloc[swing_start_i] - t_peak
    ax1.axvline(x=swing_t, color='orange', linestyle=':', alpha=0.7)
    ax1.annotate('挥拍起始', xy=(swing_t, 0), fontsize=9, color='orange')

    # 起振阈值线
    ax1.axhline(y=SWING_THRESHOLD, color='gray', linestyle=':', alpha=0.4, label=f'起振阈值 ({SWING_THRESHOLD} rad/s)')

    ax1.set_ylabel('角速度 (rad/s)')
    ax1.set_title(f'发球 #{serve_index} — 拍速 {serve_info["speed_kmh"]:.1f} km/h')
    ax1.legend(loc='upper left', fontsize=8)
    ax1.grid(True, alpha=0.3)

    # ─── 下图: 加速度 ────────────────────────────────────
    ax2 = axes[1]
    ax2.plot(t_rel, segment['accel_x'].values, 'r-', linewidth=1, alpha=0.7, label='ax')
    ax2.plot(t_rel, segment['accel_y'].values, 'g-', linewidth=1, alpha=0.7, label='ay')
    ax2.plot(t_rel, segment['accel_z'].values, 'b-', linewidth=1, alpha=0.7, label='az')

    # 标注饱和区域
    accel_mag = np.sqrt(segment['accel_x'].values**2 +
                       segment['accel_y'].values**2 +
                       segment['accel_z'].values**2)
    sat_mask = accel_mag > 15.5  # 接近 ±16g 饱和
    if np.any(sat_mask):
        sat_regions = t_rel[sat_mask]
        ax2.axhspan(-16, -15, alpha=0.1, color='red')
        ax2.axhspan(15, 16, alpha=0.1, color='red')

    ax2.axvline(x=0, color='k', linestyle='--', alpha=0.5)
    ax2.set_xlabel('时间 (ms, 以击球为0)')
    ax2.set_ylabel('加速度 (g)')
    ax2.legend(loc='upper left', fontsize=8)
    ax2.grid(True, alpha=0.3)

    plt.tight_layout()

    if output_dir:
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        fig.savefig(output_path / f'serve_{serve_index:03d}.png', dpi=150)
        print(f"  图表已保存: serve_{serve_index:03d}.png")

    plt.show()
    plt.close(fig)


def plot_batch_summary(all_results, annotations_df=None, output_dir=None):
    """绘制批量分析的汇总图表。"""
    if not all_results:
        print("没有分析结果可绘制")
        return

    fig, axes = plt.subplots(2, 2, figsize=(14, 10))

    # ─── 速度分布 ─────────────────────────────────────────
    speeds = [r['speed_kmh'] for r in all_results]
    axes[0, 0].hist(speeds, bins=15, color='steelblue', edgecolor='white', alpha=0.8)
    axes[0, 0].set_xlabel('拍头速度 (km/h)')
    axes[0, 0].set_ylabel('次数')
    axes[0, 0].set_title('拍头速度分布')
    axes[0, 0].axvline(np.mean(speeds), color='red', linestyle='--',
                       label=f'平均 {np.mean(speeds):.1f}')
    axes[0, 0].legend()

    # ─── 内旋占比分布 ─────────────────────────────────────
    ratios = [r['axial_rotation_ratio'] for r in all_results
              if r.get('axial_rotation_ratio') is not None]
    if ratios:
        axes[0, 1].hist(ratios, bins=15, color='coral', edgecolor='white', alpha=0.8)
        axes[0, 1].set_xlabel('长轴旋转占比 (%)')
        axes[0, 1].set_ylabel('次数')
        axes[0, 1].set_title('长轴旋转(内旋)占比分布')
        axes[0, 1].axvline(np.mean(ratios), color='red', linestyle='--',
                          label=f'平均 {np.mean(ratios):.1f}%')
        axes[0, 1].legend()

    # ─── 掉拍头检测结果 ──────────────────────────────────
    drop_yes = sum(1 for r in all_results if r.get('has_racket_drop') is True)
    drop_no = sum(1 for r in all_results if r.get('has_racket_drop') is False)
    if drop_yes + drop_no > 0:
        axes[1, 0].bar(['有掉拍头', '无掉拍头'], [drop_yes, drop_no],
                       color=['#4CAF50', '#FF5722'])
        axes[1, 0].set_ylabel('次数')
        axes[1, 0].set_title(f'掉拍头检测结果 (阈值={DROP_THRESHOLD} rad/s)')
        for i, v in enumerate([drop_yes, drop_no]):
            axes[1, 0].text(i, v + 0.3, str(v), ha='center', fontsize=12)

    # ─── 掉拍头幅度 vs 速度 ──────────────────────────────
    drops = [(r['speed_kmh'], r['drop_amplitude'])
             for r in all_results
             if r.get('drop_amplitude') is not None and r['drop_amplitude'] > 0]
    if drops:
        sp, dp = zip(*drops)
        axes[1, 1].scatter(sp, dp, alpha=0.6, color='steelblue')
        axes[1, 1].set_xlabel('拍头速度 (km/h)')
        axes[1, 1].set_ylabel('掉拍头幅度 (rad/s)')
        axes[1, 1].set_title('掉拍头幅度 vs 拍头速度')
        axes[1, 1].grid(True, alpha=0.3)

    plt.suptitle('发球数据分析汇总', fontsize=14, fontweight='bold')
    plt.tight_layout()

    if output_dir:
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        fig.savefig(output_path / 'batch_summary.png', dpi=150)
        print(f"汇总图表已保存: batch_summary.png")

    plt.show()
    plt.close(fig)


def plot_annotation_comparison(all_results, annotations_df, output_dir=None):
    """当有人工标注时,绘制算法结果与标注的对比图。"""
    if annotations_df is None or len(annotations_df) == 0:
        return

    n_serves = min(len(all_results), len(annotations_df))

    fig, axes = plt.subplots(1, 2, figsize=(12, 5))

    # ─── 掉拍头: 算法 vs 标注 ────────────────────────────
    if 'racket_drop' in annotations_df.columns:
        ann_drop = annotations_df['racket_drop'].head(n_serves).values
        algo_drop = [r.get('has_racket_drop', None) for r in all_results[:n_serves]]

        tp = fp = tn = fn = 0
        for ann, algo in zip(ann_drop, algo_drop):
            if algo is None:
                continue
            ann_bool = str(ann).lower().strip() in ['yes', '有', 'true', '1']
            if ann_bool and algo:
                tp += 1
            elif ann_bool and not algo:
                fn += 1
            elif not ann_bool and algo:
                fp += 1
            else:
                tn += 1

        total = tp + fp + tn + fn
        if total > 0:
            precision = tp / max(tp + fp, 1)
            recall = tp / max(tp + fn, 1)
            accuracy = (tp + tn) / total
            labels = ['TP\n(正确检测)', 'FN\n(漏检)', 'FP\n(误报)', 'TN\n(正确排除)']
            values = [tp, fn, fp, tn]
            colors = ['#4CAF50', '#FF9800', '#FF5722', '#2196F3']
            axes[0].bar(labels, values, color=colors)
            axes[0].set_title(f'掉拍头检测 — 准确率:{accuracy:.0%} 精确率:{precision:.0%} 召回率:{recall:.0%}')
            axes[0].set_ylabel('次数')
            for i, v in enumerate(values):
                axes[0].text(i, v + 0.2, str(v), ha='center', fontsize=11)

    # ─── 内旋: 算法占比 vs 标注等级 ─────────────────────
    if 'pronation' in annotations_df.columns:
        pron_data = []
        for i in range(n_serves):
            ratio = all_results[i].get('axial_rotation_ratio')
            ann = str(annotations_df['pronation'].iloc[i]).strip().lower()
            if ratio is not None and ann in ['强', 'strong', '中', 'medium', '弱', 'weak']:
                level = {'强': 3, 'strong': 3, '中': 2, 'medium': 2, '弱': 1, 'weak': 1}[ann]
                pron_data.append((level, ratio))

        if pron_data:
            levels, ratios_data = zip(*pron_data)
            jitter = np.random.uniform(-0.15, 0.15, len(levels))
            axes[1].scatter(np.array(levels) + jitter, ratios_data,
                          alpha=0.6, color='coral')
            axes[1].set_xticks([1, 2, 3])
            axes[1].set_xticklabels(['弱', '中', '强'])
            axes[1].set_xlabel('人工标注内旋等级')
            axes[1].set_ylabel('算法计算的长轴旋转占比 (%)')
            axes[1].set_title('长轴旋转占比 vs 人工标注')
            axes[1].grid(True, alpha=0.3)

    plt.tight_layout()

    if output_dir:
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        fig.savefig(output_path / 'annotation_comparison.png', dpi=150)
        print(f"标注对比图已保存: annotation_comparison.png")

    plt.show()
    plt.close(fig)


# ═══════════════════════════════════════════════════════════
#  报告生成
# ═══════════════════════════════════════════════════════════

def print_serve_analysis(results, index):
    """打印单次发球的分析结果。"""
    print(f"\n{'='*60}")
    print(f"  发球 #{index} 分析结果")
    print(f"{'='*60}")
    print(f"  拍头速度:           {results['speed_kmh']:.1f} km/h")
    print(f"  峰值 ωyz:          {results['peak_omega_yz']:.1f} rad/s")
    print(f"  峰值 ωx:           {results.get('peak_omega_x', 'N/A')} rad/s")
    print(f"  峰值 ωy:           {results.get('peak_omega_y', 'N/A')} rad/s")
    print(f"  峰值 ωz:           {results.get('peak_omega_z', 'N/A')} rad/s")
    print(f"  挥拍持续时间:       {results.get('swing_duration_ms', 'N/A')} ms")
    print(f"  波形采样数:         {results.get('sample_count', 'N/A')}")
    print()
    print(f"  ── 掉拍头检测 ──")
    print(f"  检测到掉拍头:       {'是 ✅' if results.get('has_racket_drop') else '否 ⚠️'}")
    print(f"  掉拍头幅度:         {results.get('drop_amplitude', 'N/A')} rad/s")
    print(f"  掉拍头→击球时间:    {results.get('drop_to_contact_ms', 'N/A')} ms")
    print(f"  ωy 反转幅度:        {results.get('wy_reversal_range', 'N/A')} rad/s")
    print()
    print(f"  ── 长轴旋转 (内旋) 分析 ──")
    print(f"  长轴旋转占比:       {results.get('axial_rotation_ratio', 'N/A')}%")
    print(f"  峰值长轴旋转速度:   {results.get('peak_axial_rotation', 'N/A')} rad/s")
    print()
    print(f"  ── 挥拍节奏 ──")
    print(f"  峰值时序位置:       {results.get('peak_timing_position', 'N/A')}%")
    print(f"  鞭打指数:           {results.get('whip_index', 'N/A')} rad/s²")
    print(f"  加速类型:           {results.get('acceleration_type', 'N/A')}")
    print(f"{'='*60}\n")


def generate_batch_report(all_results, output_dir=None):
    """生成批量分析报告并输出到终端和文件。"""
    n = len(all_results)
    print(f"\n{'#'*60}")
    print(f"  批量分析报告 — 共 {n} 次发球")
    print(f"{'#'*60}")

    speeds = [r['speed_kmh'] for r in all_results]
    print(f"\n  拍头速度 (km/h):")
    print(f"    平均: {np.mean(speeds):.1f}  最大: {np.max(speeds):.1f}  "
          f"最小: {np.min(speeds):.1f}  标准差: {np.std(speeds):.1f}")

    # 掉拍头统计
    drop_states = [r.get('has_racket_drop') for r in all_results if r.get('has_racket_drop') is not None]
    if drop_states:
        drop_rate = sum(d for d in drop_states) / len(drop_states) * 100
        print(f"\n  掉拍头检测率: {drop_rate:.0f}% ({sum(drop_states)}/{len(drop_states)})")

        amplitudes = [r['drop_amplitude'] for r in all_results
                     if r.get('drop_amplitude') is not None and r['drop_amplitude'] > 0]
        if amplitudes:
            print(f"  掉拍头幅度 (rad/s): 平均={np.mean(amplitudes):.1f}  "
                  f"范围=[{np.min(amplitudes):.1f}, {np.max(amplitudes):.1f}]")

        d2c = [r['drop_to_contact_ms'] for r in all_results
               if r.get('drop_to_contact_ms') is not None and r['drop_to_contact_ms'] > 0]
        if d2c:
            print(f"  掉拍头→击球时间 (ms): 平均={np.mean(d2c):.0f}  "
                  f"范围=[{np.min(d2c):.0f}, {np.max(d2c):.0f}]")

    # 内旋统计
    ratios = [r['axial_rotation_ratio'] for r in all_results
              if r.get('axial_rotation_ratio') is not None]
    if ratios:
        print(f"\n  长轴旋转占比 (%): 平均={np.mean(ratios):.1f}  "
              f"范围=[{np.min(ratios):.1f}, {np.max(ratios):.1f}]")

    peaks_ax = [r['peak_axial_rotation'] for r in all_results
                if r.get('peak_axial_rotation') is not None]
    if peaks_ax:
        print(f"  峰值长轴旋转 (rad/s): 平均={np.mean(peaks_ax):.1f}  "
              f"范围=[{np.min(peaks_ax):.1f}, {np.max(peaks_ax):.1f}]")

    # 节奏统计
    whips = [r['whip_index'] for r in all_results if r.get('whip_index') is not None]
    if whips:
        print(f"\n  鞭打指数 (rad/s²): 平均={np.mean(whips):.0f}  "
              f"范围=[{np.min(whips):.0f}, {np.max(whips):.0f}]")

    acc_types = [r['acceleration_type'] for r in all_results
                 if r.get('acceleration_type') is not None and r['acceleration_type'] != 'insufficient_data']
    if acc_types:
        from collections import Counter
        type_counts = Counter(acc_types)
        print(f"\n  加速类型分布:")
        for t, c in type_counts.most_common():
            label = {'exponential': '指数型(鞭打)', 'linear': '线性', 'decelerating': '减速型'}
            print(f"    {label.get(t, t)}: {c} 次 ({c/len(acc_types)*100:.0f}%)")

    # ─── 建议阈值 ─────────────────────────────────────────
    print(f"\n{'─'*60}")
    print(f"  建议阈值参数 (基于本次测试数据)")
    print(f"{'─'*60}")

    if amplitudes:
        suggested_drop = max(1.0, np.percentile(amplitudes, 10))
        print(f"  DROP_THRESHOLD: {suggested_drop:.1f} rad/s (当前={DROP_THRESHOLD})")
        print(f"    (取掉拍头幅度的 P10, 低于此值判定为无掉拍头)")

    if ratios:
        p25 = np.percentile(ratios, 25)
        p75 = np.percentile(ratios, 75)
        print(f"  内旋等级建议分界: 弱<{p25:.0f}% / 中={p25:.0f}-{p75:.0f}% / 强>{p75:.0f}%")

    print()

    # 输出 CSV 报告
    if output_dir:
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)
        report_file = output_path / 'analysis_report.csv'

        keys = ['speed_kmh', 'peak_omega_yz', 'has_racket_drop', 'drop_amplitude',
                'drop_to_contact_ms', 'axial_rotation_ratio', 'peak_axial_rotation',
                'peak_timing_position', 'whip_index', 'acceleration_type',
                'swing_duration_ms']

        with open(report_file, 'w', newline='', encoding='utf-8-sig') as f:
            writer = csv.DictWriter(f, fieldnames=['serve_num'] + keys, extrasaction='ignore')
            writer.writeheader()
            for i, r in enumerate(all_results, 1):
                row = {'serve_num': i}
                row.update(r)
                writer.writerow(row)

        print(f"  分析报告已保存: {report_file}")


# ═══════════════════════════════════════════════════════════
#  命令行接口
# ═══════════════════════════════════════════════════════════

def cmd_load(args):
    """加载 CSV 并显示数据概览。"""
    df = load_raw_csv(args.raw_csv)
    duration_s = (df['t'].iloc[-1] - df['t'].iloc[0]) / 1000.0
    avg_interval = np.mean(np.diff(df['t'].values))

    print(f"\n数据概览:")
    print(f"  文件: {args.raw_csv}")
    print(f"  总帧数: {len(df)}")
    print(f"  时长: {duration_s:.1f} 秒 ({duration_s/60:.1f} 分钟)")
    print(f"  平均采样间隔: {avg_interval:.1f} ms (≈{1000/avg_interval:.1f} Hz)")
    print(f"\n  角速度范围 (rad/s):")
    print(f"    ωx: [{df['omega_x'].min():.1f}, {df['omega_x'].max():.1f}]")
    print(f"    ωy: [{df['omega_y'].min():.1f}, {df['omega_y'].max():.1f}]")
    print(f"    ωz: [{df['omega_z'].min():.1f}, {df['omega_z'].max():.1f}]")
    print(f"    ωyz: [0, {df['omega_yz'].max():.1f}]")
    print(f"\n  加速度范围 (g):")
    print(f"    ax: [{df['accel_x'].min():.2f}, {df['accel_x'].max():.2f}]")
    print(f"    ay: [{df['accel_y'].min():.2f}, {df['accel_y'].max():.2f}]")
    print(f"    az: [{df['accel_z'].min():.2f}, {df['accel_z'].max():.2f}]")

    # 检查饱和
    sat_count = np.sum((np.abs(df['gx']) > 28000) | (np.abs(df['gy']) > 28000) | (np.abs(df['gz']) > 28000))
    if sat_count > 0:
        print(f"\n  ⚠️ 检测到 {sat_count} 帧陀螺仪可能饱和 (raw > 28000)")


def cmd_detect(args):
    """检测发球并显示结果。"""
    df = load_raw_csv(args.raw_csv)
    serves = detect_serves(df)

    print(f"\n检测到 {len(serves)} 次发球:")
    print(f"{'─'*50}")
    for i, s in enumerate(serves, 1):
        t_sec = s['peak_time_ms'] / 1000.0
        print(f"  #{i:3d}  时刻={t_sec:7.1f}s  "
              f"峰值ωyz={s['peak_omega_yz']:6.1f} rad/s  "
              f"拍速={s['speed_kmh']:6.1f} km/h")
    print(f"{'─'*50}")


def cmd_analyze(args):
    """分析单次或全部发球。"""
    df = load_raw_csv(args.raw_csv)
    serves = detect_serves(df)

    if not serves:
        print("未检测到任何发球")
        return

    if args.serve is not None:
        # 分析指定的发球
        idx = args.serve - 1
        if idx < 0 or idx >= len(serves):
            print(f"错误: 发球号 {args.serve} 超出范围 (1-{len(serves)})")
            return
        results = analyze_serve(df, serves[idx])
        print_serve_analysis(results, args.serve)
        plot_serve_waveform(df, serves[idx], args.serve, args.output)
    else:
        # 分析所有发球
        for i, s in enumerate(serves, 1):
            results = analyze_serve(df, s)
            print_serve_analysis(results, i)
            if args.plot:
                plot_serve_waveform(df, s, i, args.output)


def cmd_batch(args):
    """批量分析全部发球,可选与标注对比。"""
    df = load_raw_csv(args.raw_csv)
    serves = detect_serves(df)

    if not serves:
        print("未检测到任何发球")
        return

    print(f"检测到 {len(serves)} 次发球,开始批量分析...")

    all_results = []
    for i, s in enumerate(serves, 1):
        results = analyze_serve(df, s)
        all_results.append(results)
        # 进度条
        progress = i / len(serves)
        bar = '█' * int(progress * 30) + '░' * (30 - int(progress * 30))
        print(f'\r  分析中 [{bar}] {i}/{len(serves)}', end='')
    print()

    # 生成报告
    generate_batch_report(all_results, args.output)

    # 加载标注（如果有）
    annotations_df = None
    if args.annotations:
        try:
            annotations_df = pd.read_csv(args.annotations, encoding='utf-8-sig')
            print(f"\n已加载标注文件: {args.annotations} ({len(annotations_df)} 条)")
        except Exception as e:
            print(f"\n警告: 无法加载标注文件: {e}")

    # 绘制图表
    plot_batch_summary(all_results, annotations_df, args.output)
    if annotations_df is not None:
        plot_annotation_comparison(all_results, annotations_df, args.output)


def main():
    parser = argparse.ArgumentParser(
        description='智能避震器 — 测试数据分析工具',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  python test_analysis.py load data/raw.csv
  python test_analysis.py detect data/raw.csv
  python test_analysis.py analyze data/raw.csv --serve 3 --output results/
  python test_analysis.py analyze data/raw.csv --plot --output results/
  python test_analysis.py batch data/raw.csv --annotations ann.csv --output results/
        """
    )

    subparsers = parser.add_subparsers(dest='command', help='命令')

    # load
    p_load = subparsers.add_parser('load', help='加载 CSV 并显示数据概览')
    p_load.add_argument('raw_csv', help='原始数据 CSV 文件路径')

    # detect
    p_detect = subparsers.add_parser('detect', help='检测发球')
    p_detect.add_argument('raw_csv', help='原始数据 CSV 文件路径')

    # analyze
    p_analyze = subparsers.add_parser('analyze', help='分析单次或全部发球')
    p_analyze.add_argument('raw_csv', help='原始数据 CSV 文件路径')
    p_analyze.add_argument('--serve', type=int, help='指定分析哪一次发球 (1-based)')
    p_analyze.add_argument('--plot', action='store_true', help='为每次发球生成波形图')
    p_analyze.add_argument('--output', '-o', help='输出目录')

    # batch
    p_batch = subparsers.add_parser('batch', help='批量分析全部发球')
    p_batch.add_argument('raw_csv', help='原始数据 CSV 文件路径')
    p_batch.add_argument('--annotations', '-a', help='人工标注 CSV 文件路径')
    p_batch.add_argument('--output', '-o', help='输出目录', default='test_results')

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        return

    commands = {
        'load': cmd_load,
        'detect': cmd_detect,
        'analyze': cmd_analyze,
        'batch': cmd_batch,
    }
    commands[args.command](args)


if __name__ == '__main__':
    main()
