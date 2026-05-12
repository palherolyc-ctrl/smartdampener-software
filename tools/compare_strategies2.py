#!/usr/bin/env python3
"""
补充验证：调整 MIN_SPEED_KMH=30 看完整效果
重点比较 v1.1.1原版 vs 下降40%+3帧
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from test_analysis import load_raw_csv, SWING_THRESHOLD, MEDIAN_WINDOW
from pathlib import Path
import numpy as np
import pandas as pd

R = 0.30
MIN_SPEED = 30  # 降低阈值看清所有检测

def detect(df, drop_ratio, confirm_frames):
    timestamps = df['t'].values
    omega_yz = df['omega_yz'].values
    n = len(df)
    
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
            if t - timestamps[swing_start_idx] > 2000:
                state = 'IDLE'
                continue
            if w > peak_omega:
                peak_omega = w
                peak_idx = i
                drop_confirm_count = 0
                continue
            if peak_omega > 0 and (peak_omega - w) / peak_omega >= drop_ratio:
                drop_confirm_count += 1
                if drop_confirm_count >= confirm_frames:
                    speed_kmh = peak_omega * R * 3.6
                    serves.append({
                        'peak_omega_yz': peak_omega,
                        'speed_kmh': speed_kmh,
                        'peak_time_ms': timestamps[peak_idx],
                        'latency_ms': t - timestamps[peak_idx],
                    })
                    state = 'COOLDOWN'
                    cooldown_start_t = t
            else:
                drop_confirm_count = 0
        elif state == 'COOLDOWN':
            if t - cooldown_start_t >= 3000:
                state = 'IDLE'
    return serves

data_dir = Path('test data')
files = sorted(data_dir.glob('rawdata_*.csv'))

print(f"R = {R}m, MIN_SPEED 仅作显示参考")
print()

for f in files:
    df = load_raw_csv(f)
    
    s_20 = detect(df, 0.20, 3)
    s_40 = detect(df, 0.40, 3)
    
    if not s_20 and not s_40:
        continue
    
    print(f"{'='*95}")
    print(f"  {f.name}")
    print(f"{'='*95}")
    
    # 并排对比
    max_len = max(len(s_20), len(s_40))
    
    print(f"  {'v1.1.1(20%×3帧)':^40}  │  {'新方案(40%×3帧)':^40}")
    print(f"  {'#':>3} {'ωyz':>6} {'速度':>7} {'延迟':>6} {'Phase':>6}  │  {'#':>3} {'ωyz':>6} {'速度':>7} {'延迟':>6} {'Phase':>6}")
    print(f"  {'─'*40}  │  {'─'*40}")
    
    for i in range(max_len):
        left = ""
        if i < len(s_20):
            s = s_20[i]
            phase = "P2" if s['peak_omega_yz'] > 35 else "P1?"
            left = f"  {i+1:3d} {s['peak_omega_yz']:6.1f} {s['speed_kmh']:6.1f} {s['latency_ms']:5.0f}ms {phase:>5}"
        else:
            left = f"  {'':40}"
        
        right = ""
        if i < len(s_40):
            s = s_40[i]
            phase = "P2" if s['peak_omega_yz'] > 35 else "P1?"
            right = f"  {i+1:3d} {s['peak_omega_yz']:6.1f} {s['speed_kmh']:6.1f} {s['latency_ms']:5.0f}ms {phase:>5}"
        
        print(f"{left:42}  │{right}")
    
    if s_20:
        speeds = [s['speed_kmh'] for s in s_20]
        omegas = [s['peak_omega_yz'] for s in s_20]
        print(f"  20%: 均ω={np.mean(omegas):.1f}, 均速={np.mean(speeds):.1f}, σ={np.std(speeds):.1f}, 范围={min(speeds):.1f}~{max(speeds):.1f}")
    if s_40:
        speeds = [s['speed_kmh'] for s in s_40]
        omegas = [s['peak_omega_yz'] for s in s_40]
        print(f"  40%: 均ω={np.mean(omegas):.1f}, 均速={np.mean(speeds):.1f}, σ={np.std(speeds):.1f}, 范围={min(speeds):.1f}~{max(speeds):.1f}")
    
    # 检查 Phase1 dip 到底有多深
    print(f"\n  Phase1→Phase2 过渡区 dip 深度分析:")
    omega_yz_smooth = pd.Series(df['omega_yz'].values).rolling(
        MEDIAN_WINDOW, center=True, min_periods=1).median().values
    
    # 找所有大挥拍
    above = pd.Series(omega_yz_smooth > 25)
    trans = np.diff(above.astype(int))
    starts = np.where(trans == 1)[0]
    
    for s_idx in starts[:6]:
        start = max(0, s_idx - 20)
        end = min(len(df) - 1, s_idx + 60)
        seg_wyz = omega_yz_smooth[start:end+1]
        seg_t = df['t'].values[start:end+1]
        
        peak_val = seg_wyz.max()
        if peak_val < 40:
            continue
        
        peak_pos = np.argmax(seg_wyz)
        
        # 在峰值之前找可能的 Phase1 局部最大值
        pre_peak = seg_wyz[:peak_pos]
        if len(pre_peak) < 5:
            continue
        
        # 找 Phase1 的局部峰值（在全局峰值之前的最大值）
        p1_peak = 0
        p1_pos = 0
        for j in range(len(pre_peak)):
            if pre_peak[j] > p1_peak:
                p1_peak = pre_peak[j]
                p1_pos = j
        
        if p1_peak < 15:
            continue
        
        # 找 Phase1 峰值之后到全局峰值之间的最小值（dip）
        dip_zone = seg_wyz[p1_pos:peak_pos+1]
        dip_val = dip_zone.min()
        dip_pct = (p1_peak - dip_val) / p1_peak * 100
        
        print(f"    Phase1峰={p1_peak:.1f}, dip={dip_val:.1f} (下降{dip_pct:.0f}%), Phase2峰={peak_val:.1f}")
    print()
