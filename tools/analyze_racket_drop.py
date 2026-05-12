#!/usr/bin/env python3
"""分析掉拍头数据：比较有掉拍头和无掉拍头的挥拍波形差异"""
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

R = 0.30
PEAK_DROP_RATIO = 0.40
PEAK_CONFIRM_FRAMES = 3
DROP_THRESHOLD = 3.0  # current config value

def detect_with_details(df):
    """检测击球并返回每次挥拍的详细数据"""
    timestamps = df['t'].values
    omega_y = df['omega_y'].values
    omega_z = df['omega_z'].values
    omega_yz = df['omega_yz'].values
    n = len(df)
    
    omega_yz_smooth = pd.Series(omega_yz).rolling(
        MEDIAN_WINDOW, center=True, min_periods=1).median().values
    
    hits = []
    state = 'IDLE'
    swing_start_idx = -1
    peak_omega = 0.0
    peak_idx = -1
    peak_wy = 0.0
    peak_wz = 0.0
    drop_confirm_count = 0
    cooldown_start_t = 0
    
    for i in range(n):
        t = timestamps[i]
        w = omega_yz_smooth[i]
        
        if state == 'IDLE':
            if w >= SWING_THRESHOLD:
                state = 'SWING'
                swing_start_idx = i
                peak_omega = w
                peak_idx = i
                peak_wy = omega_y[i]
                peak_wz = omega_z[i]
                drop_confirm_count = 0
        elif state == 'SWING':
            if t - timestamps[swing_start_idx] > 2000:
                state = 'IDLE'
                continue
            if w > peak_omega:
                peak_omega = w
                peak_idx = i
                peak_wy = omega_y[i]
                peak_wz = omega_z[i]
                drop_confirm_count = 0
                continue
            if peak_omega > 0 and (peak_omega - w) / peak_omega >= PEAK_DROP_RATIO:
                drop_confirm_count += 1
                if drop_confirm_count >= PEAK_CONFIRM_FRAMES:
                    speed_kmh = peak_omega * R * 3.6
                    
                    # 分析掉拍头（复制算法逻辑）
                    sign_hit = 1 if peak_wy >= 0 else -1
                    max_reverse_abs = 0
                    max_reverse_idx = swing_start_idx
                    
                    for j in range(swing_start_idx, peak_idx):
                        wy_j = omega_y[j]
                        if wy_j * sign_hit < 0:
                            abs_wy = abs(wy_j)
                            if abs_wy > max_reverse_abs:
                                max_reverse_abs = abs_wy
                                max_reverse_idx = j
                    
                    has_drop = max_reverse_abs > DROP_THRESHOLD
                    drop_to_contact_ms = timestamps[peak_idx] - timestamps[max_reverse_idx] if has_drop else 0
                    
                    # 收集完整挥拍窗口数据
                    pre_idx = max(0, swing_start_idx - 30)  # ~500ms pre
                    post_idx = min(n - 1, i + 20)           # ~300ms post
                    
                    hits.append({
                        'hit_num': len(hits) + 1,
                        'peak_omega': peak_omega,
                        'peak_wy': peak_wy,
                        'peak_wz': peak_wz,
                        'speed_kmh': speed_kmh,
                        'peak_time_ms': timestamps[peak_idx],
                        'swing_start_idx': swing_start_idx,
                        'peak_idx': peak_idx,
                        'hit_idx': i,
                        'pre_idx': pre_idx,
                        'post_idx': post_idx,
                        # 掉拍头
                        'has_drop_current': has_drop,
                        'max_reverse_abs': max_reverse_abs,
                        'max_reverse_idx': max_reverse_idx,
                        'drop_to_contact_ms': drop_to_contact_ms,
                        'sign_hit': sign_hit,
                    })
                    
                    state = 'COOLDOWN'
                    cooldown_start_t = t
            else:
                drop_confirm_count = 0
        elif state == 'COOLDOWN':
            if t - cooldown_start_t >= 3000:
                state = 'IDLE'
    
    return hits

def analyze_file(filepath, label):
    df = load_raw_csv(filepath)
    hits = detect_with_details(df)
    
    timestamps = df['t'].values
    omega_y = df['omega_y'].values
    omega_z = df['omega_z'].values
    omega_yz = df['omega_yz'].values
    accel_x = df['accel_x'].values if 'accel_x' in df.columns else None
    accel_y = df['accel_y'].values if 'accel_y' in df.columns else None
    accel_z = df['accel_z'].values if 'accel_z' in df.columns else None
    
    # 将raw加速度转为g值
    ACCEL_SENS = 0.000488
    if accel_x is None:
        ax_g = df['AX'].values * ACCEL_SENS if 'AX' in df.columns else None
        ay_g = df['AY'].values * ACCEL_SENS if 'AY' in df.columns else None
        az_g = df['AZ'].values * ACCEL_SENS if 'AZ' in df.columns else None
    else:
        ax_g = accel_x
        ay_g = accel_y
        az_g = accel_z
    
    print(f"\n{'='*80}")
    print(f"  {label}: {Path(filepath).name}")
    print(f"  检测到 {len(hits)} 次击球")
    print(f"{'='*80}")
    
    for h in hits:
        print(f"\n  #{h['hit_num']:2d}  ωyz={h['peak_omega']:.1f} rad/s  "
              f"speed={h['speed_kmh']:.1f} km/h  "
              f"peak_ωy={h['peak_wy']:.1f}  peak_ωz={h['peak_wz']:.1f}  "
              f"sign_hit={'+'if h['sign_hit']>0 else '-'}")
        print(f"       当前算法: has_drop={h['has_drop_current']}  "
              f"reverse_abs={h['max_reverse_abs']:.1f} rad/s  "
              f"drop_to_contact={h['drop_to_contact_ms']:.0f} ms")
        
        # ωy在击球前的详细变化
        si = h['swing_start_idx']
        pi = h['peak_idx']
        print(f"       挥拍区间: idx {si}→{pi}, "
              f"t={timestamps[si]:.0f}→{timestamps[pi]:.0f} ms, "
              f"duration={timestamps[pi]-timestamps[si]:.0f} ms")
        
        # Phase分析：找Peak2前200ms内的ωy反转
        t_peak = timestamps[pi]
        # 看击球前200ms的ωy走势
        window_200ms = []
        window_100ms = []
        for j in range(si, pi+1):
            dt = t_peak - timestamps[j]
            wy_j = omega_y[j]
            if dt <= 200:
                window_200ms.append((dt, wy_j))
            if dt <= 100:
                window_100ms.append((dt, wy_j))
        
        if window_200ms:
            wys_200 = [x[1] for x in window_200ms]
            print(f"       击球前200ms ωy: min={min(wys_200):.1f}, max={max(wys_200):.1f}, "
                  f"range={max(wys_200)-min(wys_200):.1f}")
        if window_100ms:
            wys_100 = [x[1] for x in window_100ms]
            print(f"       击球前100ms ωy: min={min(wys_100):.1f}, max={max(wys_100):.1f}, "
                  f"range={max(wys_100)-min(wys_100):.1f}")
        
        # ωx (长轴) 在挥拍区间
        if 'omega_x' in df.columns:
            wx_vals = df['omega_x'].values[si:pi+1]
        else:
            wx_vals = df['GX'].values[si:pi+1] * GYRO_SENSITIVITY * DEG_TO_RAD
        print(f"       ωx(长轴): min={wx_vals.min():.1f}, max={wx_vals.max():.1f}, "
              f"peak_abs={np.max(np.abs(wx_vals)):.1f} rad/s")
    
    return hits, df

# 主程序
data_dir = Path('test data')

# 找到3月31日的数据文件
files_0331 = sorted(data_dir.glob('rawdata_20260331_*.csv'))
print(f"找到 {len(files_0331)} 个3月31日数据文件:")
for f in files_0331:
    print(f"  {f.name}")

all_hits = {}
all_dfs = {}
for f in files_0331:
    label = f.stem
    hits, df = analyze_file(f, label)
    all_hits[label] = hits
    all_dfs[label] = df

# 绘制波形对比
if len(files_0331) >= 2:
    fig, axes = plt.subplots(len(files_0331), 1, figsize=(16, 6*len(files_0331)))
    if len(files_0331) == 1:
        axes = [axes]
    
    for idx, f in enumerate(files_0331):
        label = f.stem
        df = all_dfs[label]
        hits = all_hits[label]
        ax = axes[idx]
        
        t = df['t'].values / 1000  # 秒
        
        if 'omega_y' in df.columns:
            wy = df['omega_y'].values
            wz = df['omega_z'].values  
        else:
            wy = df['GY'].values * GYRO_SENSITIVITY * DEG_TO_RAD
            wz = df['GZ'].values * GYRO_SENSITIVITY * DEG_TO_RAD
        wyz = df['omega_yz'].values if 'omega_yz' in df.columns else np.sqrt(wy**2 + wz**2)
        
        ax.plot(t, wy, 'b-', alpha=0.7, label='ωy')
        ax.plot(t, wz, 'g-', alpha=0.7, label='ωz')
        ax.plot(t, wyz, 'r-', alpha=0.5, label='ωyz')
        
        for h in hits:
            t_peak = df['t'].values[h['peak_idx']] / 1000
            ax.axvline(t_peak, color='red', linestyle='--', alpha=0.5)
            ax.annotate(f"#{h['hit_num']}\n{h['speed_kmh']:.0f}km/h\nrev={h['max_reverse_abs']:.1f}",
                       (t_peak, h['peak_omega']), fontsize=8, ha='center')
        
        ax.set_title(f'{label} ({len(hits)} hits)')
        ax.set_xlabel('时间 (s)')
        ax.set_ylabel('角速度 (rad/s)')
        ax.legend()
        ax.grid(True, alpha=0.3)
    
    plt.tight_layout()
    plt.savefig('test data/racket_drop_analysis.png', dpi=120)
    print(f"\n已保存波形图: test data/racket_drop_analysis.png")

# 如果有2个文件，做分组统计
if len(files_0331) >= 2:
    labels = list(all_hits.keys())
    print(f"\n\n{'='*80}")
    print(f"  掉拍头检测对比分析")
    print(f"{'='*80}")
    
    for label in labels:
        hits = all_hits[label]
        if not hits:
            print(f"\n  {label}: 无击球检测")
            continue
        rev_vals = [h['max_reverse_abs'] for h in hits]
        drop_flags = [h['has_drop_current'] for h in hits]
        speeds = [h['speed_kmh'] for h in hits]
        
        print(f"\n  {label}:")
        print(f"    击球数: {len(hits)}")
        print(f"    当前算法判定有掉拍头: {sum(drop_flags)}/{len(hits)}")
        print(f"    反转幅度(rad/s): {[f'{v:.1f}' for v in rev_vals]}")
        print(f"    速度(km/h): {[f'{v:.1f}' for v in speeds]}")
        print(f"    反转幅度 mean={np.mean(rev_vals):.1f}, "
              f"median={np.median(rev_vals):.1f}, "
              f"min={np.min(rev_vals):.1f}, max={np.max(rev_vals):.1f}")
