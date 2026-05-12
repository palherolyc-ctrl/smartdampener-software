#!/usr/bin/env python3
"""绘制典型挥拍波形图：wy, wz, wyz, ax, ay, az"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from test_analysis import load_raw_csv, SWING_THRESHOLD, MEDIAN_WINDOW, PEAK_DROP_RATIO, PEAK_CONFIRM_FRAMES
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
import matplotlib.pyplot as plt

matplotlib.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
matplotlib.rcParams['axes.unicode_minus'] = False

R = 0.30

def detect_hits(df):
    timestamps = df['t'].values
    omega_yz = df['omega_yz'].values
    n = len(df)
    omega_yz_smooth = pd.Series(omega_yz).rolling(
        MEDIAN_WINDOW, center=True, min_periods=1).median().values

    hits = []
    state = 'IDLE'
    swing_start_idx = -1
    peak_omega = 0.0
    peak_idx = -1
    drop_confirm = 0
    cooldown_t = 0

    for i in range(n):
        t = timestamps[i]
        w = omega_yz_smooth[i]
        if state == 'IDLE':
            if w >= SWING_THRESHOLD:
                state = 'SWING'
                swing_start_idx = i
                peak_omega = w
                peak_idx = i
                drop_confirm = 0
        elif state == 'SWING':
            if t - timestamps[swing_start_idx] > 2000:
                state = 'IDLE'; continue
            if w > peak_omega:
                peak_omega = w; peak_idx = i; drop_confirm = 0; continue
            if peak_omega > 0 and (peak_omega - w) / peak_omega >= PEAK_DROP_RATIO:
                drop_confirm += 1
                if drop_confirm >= PEAK_CONFIRM_FRAMES:
                    speed_kmh = peak_omega * R * 3.6
                    hits.append({
                        'num': len(hits) + 1,
                        'swing_start_idx': swing_start_idx,
                        'peak_idx': peak_idx,
                        'hit_idx': i,
                        'peak_omega': peak_omega,
                        'speed_kmh': speed_kmh,
                    })
                    state = 'COOLDOWN'; cooldown_t = t
            else:
                drop_confirm = 0
        elif state == 'COOLDOWN':
            if t - cooldown_t >= 3000:
                state = 'IDLE'
    return hits


def plot_single_hit(df, hit, title, output_path):
    """绘制单次击球的完整波形：前1000ms 到 后300ms"""
    si = hit['swing_start_idx']
    pi = hit['peak_idx']
    hi = hit['hit_idx']
    
    timestamps = df['t'].values
    t_swing = timestamps[si]
    t_peak = timestamps[pi]
    
    # 窗口：swing_start 前 1000ms 到 hit 后 300ms
    t_start = t_swing - 1000
    t_end = timestamps[hi] + 300
    
    mask = (timestamps >= t_start) & (timestamps <= t_end)
    indices = np.where(mask)[0]
    
    t_rel = timestamps[indices] - t_peak  # 以击球峰值为 0

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(16, 10), sharex=True)
    
    # ─── 上图：角速度 ───
    wy = df['omega_y'].values[indices]
    wz = df['omega_z'].values[indices]
    wyz = df['omega_yz'].values[indices]
    
    ax1.plot(t_rel, wy, color='#4CAF50', linewidth=1.5, label='ωy', alpha=0.8)
    ax1.plot(t_rel, wz, color='#2196F3', linewidth=1.5, label='ωz', alpha=0.8)
    ax1.plot(t_rel, wyz, color='#E91E63', linewidth=2.5, label='ωyz (合成)')
    
    # 标注
    ax1.axvline(t_swing - t_peak, color='orange', linestyle='--', alpha=0.7, linewidth=1.5, label=f'swing_start (ωyz>{SWING_THRESHOLD})')
    ax1.axvline(0, color='red', linestyle='-', alpha=0.7, linewidth=1.5, label='击球峰值')
    ax1.axhline(SWING_THRESHOLD, color='gray', linestyle=':', alpha=0.4)
    ax1.axhline(0, color='gray', linestyle='-', alpha=0.2)
    
    # 预缓冲区域标注
    prebuf_start = t_swing - t_peak - 500
    prebuf_end = t_swing - t_peak
    ax1.axvspan(prebuf_start, prebuf_end, alpha=0.08, color='green', label='预缓冲 500ms')
    
    ax1.set_ylabel('角速度 (rad/s)', fontsize=12)
    ax1.set_title(title, fontsize=14, fontweight='bold')
    ax1.legend(loc='upper left', fontsize=9, ncol=2)
    ax1.grid(True, alpha=0.3)
    
    # ─── 下图：加速度 ───
    ax_g = df['accel_x'].values[indices]
    ay_g = df['accel_y'].values[indices]
    az_g = df['accel_z'].values[indices]
    
    ax2.plot(t_rel, ax_g, color='#F44336', linewidth=1.5, label='ax (长轴)', alpha=0.9)
    ax2.plot(t_rel, ay_g, color='#4CAF50', linewidth=1.5, label='ay', alpha=0.8)
    ax2.plot(t_rel, az_g, color='#2196F3', linewidth=1.5, label='az', alpha=0.8)
    
    # 饱和线
    ax2.axhline(16, color='red', linestyle=':', alpha=0.3, label='±16g 饱和')
    ax2.axhline(-16, color='red', linestyle=':', alpha=0.3)
    
    ax2.axvline(t_swing - t_peak, color='orange', linestyle='--', alpha=0.7, linewidth=1.5)
    ax2.axvline(0, color='red', linestyle='-', alpha=0.7, linewidth=1.5)
    ax2.axvspan(prebuf_start, prebuf_end, alpha=0.08, color='green')
    ax2.axhline(0, color='gray', linestyle='-', alpha=0.2)
    
    ax2.set_ylabel('加速度 (g)', fontsize=12)
    ax2.set_xlabel('时间 (ms, 以击球峰值为 0)', fontsize=12)
    ax2.legend(loc='upper left', fontsize=9, ncol=2)
    ax2.grid(True, alpha=0.3)
    
    plt.tight_layout()
    plt.savefig(output_path, dpi=150, bbox_inches='tight')
    print(f"已保存: {output_path}")
    plt.close()


# 主程序
data_dir = Path('test data')
files = sorted(data_dir.glob('rawdata_20260331_*.csv'))

for f in files:
    df = load_raw_csv(f)
    hits = detect_hits(df)
    
    if '095418' in f.name:
        label = '有掉拍头'
        # 选 #4 或 #5 这种典型的好球（排除 #9 #10 异常）
        for h in hits:
            if h['speed_kmh'] > 60 and h['num'] <= 8:
                plot_single_hit(df, h, 
                    f'{label} — 第{h["num"]}拍 (速度 {h["speed_kmh"]:.1f} km/h)',
                    f'test data/waveform_drop_hit{h["num"]}.png')
                break
    elif '095659' in f.name:
        label = '无掉拍头'
        for h in hits:
            if h['speed_kmh'] > 45:
                plot_single_hit(df, h,
                    f'{label} — 第{h["num"]}拍 (速度 {h["speed_kmh"]:.1f} km/h)',
                    f'test data/waveform_nodrop_hit{h["num"]}.png')
                break
