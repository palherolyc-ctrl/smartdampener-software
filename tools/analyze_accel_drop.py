#!/usr/bin/env python3
"""分析加速度计数据用于掉拍头检测可行性"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from test_analysis import load_raw_csv, SWING_THRESHOLD, MEDIAN_WINDOW, GYRO_SENSITIVITY, DEG_TO_RAD
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
import matplotlib.pyplot as plt

matplotlib.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
matplotlib.rcParams['axes.unicode_minus'] = False

ACCEL_SENS = 0.000488  # g/LSB
R = 0.30
PEAK_DROP_RATIO = 0.40
PEAK_CONFIRM_FRAMES = 3

def detect_hits(df):
    """检测击球，返回包含索引信息的击球列表"""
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
                    pre_idx = max(0, swing_start_idx - 30)
                    post_idx = min(n - 1, i + 20)
                    hits.append({
                        'num': len(hits) + 1,
                        'swing_start_idx': swing_start_idx,
                        'peak_idx': peak_idx,
                        'hit_idx': i,
                        'pre_idx': pre_idx,
                        'post_idx': post_idx,
                        'peak_omega': peak_omega,
                        'speed_kmh': speed_kmh,
                        'peak_time_ms': timestamps[peak_idx],
                    })
                    state = 'COOLDOWN'; cooldown_t = t
            else:
                drop_confirm = 0
        elif state == 'COOLDOWN':
            if t - cooldown_t >= 3000:
                state = 'IDLE'
    return hits

def analyze_accel(df, hits, label):
    """分析每次击球前后的加速度信号"""
    timestamps = df['t'].values
    
    # 加速度 (g) - load_raw_csv already converts
    ax_g = df['accel_x'].values
    ay_g = df['accel_y'].values
    az_g = df['accel_z'].values
    a_total = np.sqrt(ax_g**2 + ay_g**2 + az_g**2)
    
    # 角速度 (rad/s) - load_raw_csv already converts
    wy = df['omega_y'].values
    wz = df['omega_z'].values
    wx_vals = df['omega_x'].values
    wyz = df['omega_yz'].values
    
    print(f"\n{'='*90}")
    print(f"  {label} — 加速度分析 ({len(hits)} hits)")
    print(f"{'='*90}")
    
    results = []
    
    for h in hits:
        si = h['swing_start_idx']
        pi = h['peak_idx']
        hi = h['hit_idx']
        pre = h['pre_idx']
        post = h['post_idx']
        t_peak = timestamps[pi]
        
        # 击球前的分析窗口（挥拍开始到击球峰值）
        swing_ax = ax_g[si:pi+1]
        swing_ay = ay_g[si:pi+1]
        swing_az = az_g[si:pi+1]
        swing_a_total = a_total[si:pi+1]
        swing_t = timestamps[si:pi+1]
        swing_wx = wx_vals[si:pi+1]
        
        # 击球前200ms窗口
        mask_200 = (swing_t >= t_peak - 200) & (swing_t <= t_peak)
        mask_300 = (swing_t >= t_peak - 300) & (swing_t <= t_peak)
        mask_500 = (swing_t >= t_peak - 500) & (swing_t <= t_peak)
        
        # 加速度特征
        # 1. ay (沿拍杆方向的加速度) - 掉拍头时拍头下坠会在ay上产生特征
        # 2. az (垂直于拍面方向) - 掉拍头时拍面翻转会有az变化
        # 3. a_total 总加速度
        
        # 击球前整个挥拍过程
        peak_ay = np.max(np.abs(swing_ay))
        peak_az = np.max(np.abs(swing_az))
        peak_ax = np.max(np.abs(swing_ax))
        peak_a = np.max(swing_a_total)
        
        # 击球前200ms
        if np.any(mask_200):
            ay_200 = swing_ay[mask_200]
            az_200 = swing_az[mask_200]
            ax_200 = swing_ax[mask_200]
            a_200 = swing_a_total[mask_200]
            ay_200_range = np.max(ay_200) - np.min(ay_200)
            az_200_range = np.max(az_200) - np.min(az_200)
            ax_200_range = np.max(ax_200) - np.min(ax_200)
            a_200_peak = np.max(a_200)
        else:
            ay_200_range = az_200_range = ax_200_range = a_200_peak = 0
            
        # 击球前300ms
        if np.any(mask_300):
            ay_300 = swing_ay[mask_300]
            az_300 = swing_az[mask_300]
            ax_300 = swing_ax[mask_300]
            ay_300_range = np.max(ay_300) - np.min(ay_300)
            az_300_range = np.max(az_300) - np.min(az_300)
            ax_300_range = np.max(ax_300) - np.min(ax_300)
        else:
            ay_300_range = az_300_range = ax_300_range = 0
        
        # ωx 特征
        peak_wx_abs = np.max(np.abs(swing_wx))
        
        # 计算离心加速度 a_centri = ω² × R（估算）
        peak_wyz = np.max(wyz[si:pi+1])
        a_centri_peak = peak_wyz**2 * R  # m/s² → g
        a_centri_peak_g = a_centri_peak / 9.81
        
        result = {
            'num': h['num'],
            'speed_kmh': h['speed_kmh'],
            'peak_omega': h['peak_omega'],
            'peak_wx': peak_wx_abs,
            'peak_ay_g': peak_ay,
            'peak_az_g': peak_az,
            'peak_ax_g': peak_ax,
            'peak_a_g': peak_a,
            'ay_200_range': ay_200_range,
            'az_200_range': az_200_range,
            'ax_200_range': ax_200_range,
            'ay_300_range': ay_300_range,
            'az_300_range': az_300_range,
            'ax_300_range': ax_300_range,
            'a_200_peak': a_200_peak,
            'a_centri_peak_g': a_centri_peak_g,
        }
        results.append(result)
        
        print(f"\n  #{h['num']:2d}  speed={h['speed_kmh']:.1f}km/h  ω_peak={h['peak_omega']:.1f} rad/s")
        print(f"       整体: |ax|={peak_ax:.2f}g  |ay|={peak_ay:.2f}g  |az|={peak_az:.2f}g  |a|={peak_a:.2f}g")
        print(f"       前200ms: ax_range={ax_200_range:.2f}g  ay_range={ay_200_range:.2f}g  az_range={az_200_range:.2f}g  a_peak={a_200_peak:.2f}g")
        print(f"       前300ms: ax_range={ax_300_range:.2f}g  ay_range={ay_300_range:.2f}g  az_range={az_300_range:.2f}g")
        print(f"       ωx_peak={peak_wx_abs:.1f} rad/s  离心加速度≈{a_centri_peak_g:.1f}g")
    
    return results

# 主程序
data_dir = Path('test data')
files = sorted(data_dir.glob('rawdata_20260331_*.csv'))
print(f"找到 {len(files)} 个数据文件")

all_results = {}
all_dfs = {}
all_hits = {}

for f in files:
    df = load_raw_csv(f)
    hits = detect_hits(df)
    label = f.stem
    results = analyze_accel(df, hits, label)
    all_results[label] = results
    all_dfs[label] = df
    all_hits[label] = hits

# 对比统计
print(f"\n\n{'='*90}")
print(f"  加速度特征对比统计")
print(f"{'='*90}")

for label, results in all_results.items():
    if not results:
        continue
    print(f"\n  {label} ({len(results)} hits):")
    
    # 过滤掉明显不是真正击球的（speed < 40km/h）
    real = [r for r in results if r['speed_kmh'] >= 40]
    if not real:
        print("    无有效击球")
        continue
    
    print(f"    有效击球: {len(real)}")
    
    metrics = ['peak_ax_g', 'peak_ay_g', 'peak_az_g', 'peak_a_g',
               'ax_200_range', 'ay_200_range', 'az_200_range', 'a_200_peak',
               'ax_300_range', 'ay_300_range', 'az_300_range',
               'peak_wx']
    
    for m in metrics:
        vals = [r[m] for r in real]
        print(f"    {m:20s}: mean={np.mean(vals):.2f}  min={np.min(vals):.2f}  max={np.max(vals):.2f}  std={np.std(vals):.2f}")

# 绘制对比波形图：选每组的第一次击球做详细对比
if len(files) >= 2:
    fig, axes = plt.subplots(len(files), 3, figsize=(20, 6*len(files)))
    
    for fi, f in enumerate(files):
        label = f.stem
        df = all_dfs[label]
        hits = all_hits[label]
        
        # 只看有效击球
        real_hits = [h for h in hits if h['speed_kmh'] >= 40]
        if not real_hits:
            continue
        
        # 取第一次击球做详细展示
        h = real_hits[0]
        pre = h['pre_idx']
        post = h['post_idx']
        t = (df['t'].values[pre:post+1] - df['t'].values[h['peak_idx']]) / 1000  # 相对peak时间(s)
        
        ax_g = df['accel_x'].values[pre:post+1]
        ay_g = df['accel_y'].values[pre:post+1]
        az_g = df['accel_z'].values[pre:post+1]
        
        wy = df['omega_y'].values[pre:post+1]
        wz = df['omega_z'].values[pre:post+1]
        wx_v = df['omega_x'].values[pre:post+1]
        wyz = df['omega_yz'].values[pre:post+1]
        
        # Plot 1: 角速度
        ax1 = axes[fi][0]
        ax1.plot(t, wy, 'b-', label='ωy')
        ax1.plot(t, wz, 'g-', label='ωz')
        ax1.plot(t, wx_v, 'm-', label='ωx')
        ax1.plot(t, wyz, 'r-', alpha=0.5, label='ωyz')
        ax1.axvline(0, color='red', linestyle='--', alpha=0.5, label='peak')
        ax1.set_title(f'{label} hit#{h["num"]} 角速度')
        ax1.set_ylabel('rad/s')
        ax1.legend(fontsize=8)
        ax1.grid(True, alpha=0.3)
        
        # Plot 2: 加速度 xyz
        ax2 = axes[fi][1]
        ax2.plot(t, ax_g, 'r-', label='ax')
        ax2.plot(t, ay_g, 'g-', label='ay')
        ax2.plot(t, az_g, 'b-', label='az')
        ax2.axvline(0, color='red', linestyle='--', alpha=0.5)
        ax2.set_title(f'加速度 (g)')
        ax2.set_ylabel('g')
        ax2.legend(fontsize=8)
        ax2.grid(True, alpha=0.3)
        
        # Plot 3: 加速度总量
        a_total = np.sqrt(ax_g**2 + ay_g**2 + az_g**2)
        ax3 = axes[fi][2]
        ax3.plot(t, a_total, 'k-', label='|a|')
        ax3.axvline(0, color='red', linestyle='--', alpha=0.5)
        ax3.set_title(f'加速度总量 (g)')
        ax3.set_ylabel('g')
        ax3.legend(fontsize=8)
        ax3.grid(True, alpha=0.3)
    
    plt.tight_layout()
    plt.savefig('test data/accel_drop_analysis.png', dpi=120)
    print(f"\n已保存波形图: test data/accel_drop_analysis.png")
    
    # 再画一个所有击球的散点对比图
    fig2, axes2 = plt.subplots(2, 2, figsize=(14, 10))
    
    colors = ['red', 'blue']
    labels_list = list(all_results.keys())
    display_labels = ['有掉拍头', '无掉拍头'] if len(labels_list) >= 2 else labels_list
    
    for i, (label, results) in enumerate(all_results.items()):
        real = [r for r in results if r['speed_kmh'] >= 40]
        if not real:
            continue
        c = colors[i % len(colors)]
        dl = display_labels[i] if i < len(display_labels) else label
        
        # ax peak
        axes2[0][0].scatter(range(len(real)), [r['peak_ax_g'] for r in real], 
                           c=c, label=dl, alpha=0.7, s=60)
        axes2[0][0].set_title('|ax| peak (g)')
        axes2[0][0].set_ylabel('g')
        
        # ay peak
        axes2[0][1].scatter(range(len(real)), [r['peak_ay_g'] for r in real],
                           c=c, label=dl, alpha=0.7, s=60)
        axes2[0][1].set_title('|ay| peak (g)')
        
        # az peak
        axes2[1][0].scatter(range(len(real)), [r['peak_az_g'] for r in real],
                           c=c, label=dl, alpha=0.7, s=60)
        axes2[1][0].set_title('|az| peak (g)')
        axes2[1][0].set_ylabel('g')
        axes2[1][0].set_xlabel('击球序号')
        
        # ωx peak for comparison
        axes2[1][1].scatter(range(len(real)), [r['peak_wx'] for r in real],
                           c=c, label=dl, alpha=0.7, s=60)
        axes2[1][1].set_title('|ωx| peak (rad/s)')
        axes2[1][1].set_xlabel('击球序号')
    
    for ax in axes2.flat:
        ax.legend()
        ax.grid(True, alpha=0.3)
    
    plt.tight_layout()
    plt.savefig('test data/accel_drop_scatter.png', dpi=120)
    print(f"已保存散点图: test data/accel_drop_scatter.png")
