#!/usr/bin/env python3
"""
对比两种策略:
A: 40%下降阈值 (简单参数调整)
B: Phase2感知 — 检测方向反转后才开始追峰

策略B逻辑:
  IDLE → SWING (ωyz>5) → 记录初始方向(ωy,ωz) → 等待方向反转(dot<0)
  → PHASE2 (从此刻开始追峰) → 峰值下降20%×3帧确认 → COOLDOWN
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from test_analysis import load_raw_csv, SWING_THRESHOLD, MEDIAN_WINDOW
from pathlib import Path
import numpy as np
import pandas as pd

R = 0.30
MIN_SPEED = 30

def detect_40pct(df):
    """策略A: 40%下降+3帧确认"""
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
                state = 'IDLE'; continue
            if w > peak_omega:
                peak_omega = w; peak_idx = i; drop_confirm_count = 0; continue
            if peak_omega > 0 and (peak_omega - w) / peak_omega >= 0.40:
                drop_confirm_count += 1
                if drop_confirm_count >= 3:
                    serves.append({
                        'peak_idx': peak_idx, 'peak_omega_yz': peak_omega,
                        'speed_kmh': peak_omega * R * 3.6,
                        'peak_time_ms': timestamps[peak_idx],
                        'confirm_time_ms': t,
                        'latency_ms': t - timestamps[peak_idx],
                        'trigger': 'drop40%',
                    })
                    state = 'COOLDOWN'; cooldown_start_t = t
            else:
                drop_confirm_count = 0
        elif state == 'COOLDOWN':
            if t - cooldown_start_t >= 3000: state = 'IDLE'
    return serves

def detect_phase2_aware(df):
    """策略B: Phase2感知 — 先检测方向反转，再追峰"""
    timestamps = df['t'].values
    omega_yz = df['omega_yz'].values
    omega_y = df['omega_y'].values
    omega_z = df['omega_z'].values
    n = len(df)
    omega_yz_smooth = pd.Series(omega_yz).rolling(
        MEDIAN_WINDOW, center=True, min_periods=1).median().values
    
    serves = []
    state = 'IDLE'
    swing_start_idx = -1
    # Phase1 方向记录
    initial_wy = 0
    initial_wz = 0
    p1_peak_omega = 0  # Phase1阶段最大ωyz
    p1_peak_wy = 0
    p1_peak_wz = 0
    # Phase2 峰值追踪
    peak_omega = 0.0
    peak_idx = -1
    cooldown_start_t = 0
    drop_confirm_count = 0
    
    for i in range(n):
        t = timestamps[i]
        w = omega_yz_smooth[i]
        wy = omega_y[i]
        wz = omega_z[i]
        
        if state == 'IDLE':
            if w >= SWING_THRESHOLD:
                state = 'SWING'
                swing_start_idx = i
                initial_wy = wy
                initial_wz = wz
                p1_peak_omega = w
                p1_peak_wy = wy
                p1_peak_wz = wz
                peak_omega = 0
                peak_idx = -1
                drop_confirm_count = 0
        
        elif state == 'SWING':
            # Phase1: 等待方向反转
            if t - timestamps[swing_start_idx] > 2000:
                state = 'IDLE'; continue
            
            # 更新 Phase1 峰值(用于方向参考)
            if w > p1_peak_omega:
                p1_peak_omega = w
                p1_peak_wy = wy
                p1_peak_wz = wz
            
            # 检测方向反转: 用 Phase1 峰值方向 vs 当前方向
            # 要求 Phase1 已经有足够大的角速度才检查反转
            if p1_peak_omega > SWING_THRESHOLD * 2:
                dot = p1_peak_wy * wy + p1_peak_wz * wz
                if dot < 0 and w > SWING_THRESHOLD:
                    # 进入 Phase2
                    state = 'PHASE2'
                    peak_omega = w
                    peak_idx = i
                    drop_confirm_count = 0
                    continue
        
        elif state == 'PHASE2':
            if t - timestamps[swing_start_idx] > 2000:
                state = 'IDLE'; continue
            
            if w > peak_omega:
                peak_omega = w; peak_idx = i; drop_confirm_count = 0; continue
            
            # Phase2内用20%下降确认(已经在正确的phase了)
            if peak_omega > 0 and (peak_omega - w) / peak_omega >= 0.20:
                drop_confirm_count += 1
                if drop_confirm_count >= 3:
                    serves.append({
                        'peak_idx': peak_idx, 'peak_omega_yz': peak_omega,
                        'speed_kmh': peak_omega * R * 3.6,
                        'peak_time_ms': timestamps[peak_idx],
                        'confirm_time_ms': t,
                        'latency_ms': t - timestamps[peak_idx],
                        'trigger': 'phase2+drop20%',
                        'p1_peak': p1_peak_omega,
                    })
                    state = 'COOLDOWN'; cooldown_start_t = t
            else:
                drop_confirm_count = 0
        
        elif state == 'COOLDOWN':
            if t - cooldown_start_t >= 3000: state = 'IDLE'
    
    return serves

# 处理没有Phase2（低速轻挥）的情况：策略B会漏掉，需要fallback
def detect_phase2_with_fallback(df):
    """策略B+: Phase2感知 + 若未检测到反转则回退到普通20%"""
    timestamps = df['t'].values
    omega_yz = df['omega_yz'].values
    omega_y = df['omega_y'].values
    omega_z = df['omega_z'].values
    n = len(df)
    omega_yz_smooth = pd.Series(omega_yz).rolling(
        MEDIAN_WINDOW, center=True, min_periods=1).median().values
    
    serves = []
    state = 'IDLE'
    swing_start_idx = -1
    initial_wy = 0
    initial_wz = 0
    p1_peak_omega = 0
    p1_peak_wy = 0
    p1_peak_wz = 0
    peak_omega = 0.0
    peak_idx = -1
    cooldown_start_t = 0
    drop_confirm_count = 0
    # fallback: 同时用整体峰值追踪
    global_peak_omega = 0.0
    global_peak_idx = -1
    global_drop_count = 0
    
    for i in range(n):
        t = timestamps[i]
        w = omega_yz_smooth[i]
        wy = omega_y[i]
        wz = omega_z[i]
        
        if state == 'IDLE':
            if w >= SWING_THRESHOLD:
                state = 'SWING'
                swing_start_idx = i
                p1_peak_omega = w
                p1_peak_wy = wy
                p1_peak_wz = wz
                global_peak_omega = w
                global_peak_idx = i
                global_drop_count = 0
                peak_omega = 0
                peak_idx = -1
                drop_confirm_count = 0
        
        elif state == 'SWING':
            if t - timestamps[swing_start_idx] > 2000:
                state = 'IDLE'; continue
            
            # 更新全局峰值(fallback用)
            if w > global_peak_omega:
                global_peak_omega = w; global_peak_idx = i; global_drop_count = 0
                p1_peak_omega = w; p1_peak_wy = wy; p1_peak_wz = wz
            else:
                # fallback: 20%下降检查
                if global_peak_omega > 0 and (global_peak_omega - w) / global_peak_omega >= 0.20:
                    global_drop_count += 1
                    if global_drop_count >= 3:
                        # 没检测到反转，用全局峰值（低速挥拍）
                        serves.append({
                            'peak_idx': global_peak_idx, 'peak_omega_yz': global_peak_omega,
                            'speed_kmh': global_peak_omega * R * 3.6,
                            'peak_time_ms': timestamps[global_peak_idx],
                            'confirm_time_ms': t,
                            'latency_ms': t - timestamps[global_peak_idx],
                            'trigger': 'fallback20%',
                        })
                        state = 'COOLDOWN'; cooldown_start_t = t; continue
                else:
                    global_drop_count = 0
            
            # 检测方向反转
            if p1_peak_omega > SWING_THRESHOLD * 2:
                dot = p1_peak_wy * wy + p1_peak_wz * wz
                if dot < 0 and w > SWING_THRESHOLD:
                    state = 'PHASE2'
                    peak_omega = w
                    peak_idx = i
                    drop_confirm_count = 0
                    continue
        
        elif state == 'PHASE2':
            if t - timestamps[swing_start_idx] > 2000:
                state = 'IDLE'; continue
            if w > peak_omega:
                peak_omega = w; peak_idx = i; drop_confirm_count = 0; continue
            if peak_omega > 0 and (peak_omega - w) / peak_omega >= 0.20:
                drop_confirm_count += 1
                if drop_confirm_count >= 3:
                    serves.append({
                        'peak_idx': peak_idx, 'peak_omega_yz': peak_omega,
                        'speed_kmh': peak_omega * R * 3.6,
                        'peak_time_ms': timestamps[peak_idx],
                        'confirm_time_ms': t,
                        'latency_ms': t - timestamps[peak_idx],
                        'trigger': 'phase2+drop20%',
                    })
                    state = 'COOLDOWN'; cooldown_start_t = t
            else:
                drop_confirm_count = 0
        
        elif state == 'COOLDOWN':
            if t - cooldown_start_t >= 3000: state = 'IDLE'
    
    return serves


# ═══════════════════════════════════════
# 运行对比
# ═══════════════════════════════════════
data_dir = Path('test data')
target_files = ['rawdata_20260328_115132.csv', 'rawdata_20260328_172451.csv', 'rawdata_20260328_172648.csv']

methods = [
    ('A: 40%下降', detect_40pct),
    ('B: Phase2感知(纯)', detect_phase2_aware),
    ('B+: Phase2感知+fallback', detect_phase2_with_fallback),
]

for fname in target_files:
    fpath = data_dir / fname
    if not fpath.exists():
        continue
    df = load_raw_csv(fpath)
    
    print(f"\n{'='*100}")
    print(f"  {fname}")
    print(f"{'='*100}")
    
    for mname, mfunc in methods:
        serves = mfunc(df)
        
        # 分类统计
        high = [s for s in serves if s['peak_omega_yz'] > 35]  # 真实击球
        low = [s for s in serves if s['peak_omega_yz'] <= 35]  # 轻挥
        
        print(f"\n  [{mname}]")
        if high:
            speeds = [s['speed_kmh'] for s in high]
            omegas = [s['peak_omega_yz'] for s in high]
            latencies = [s['latency_ms'] for s in high]
            print(f"    真实击球(ω>35): {len(high)}次")
            for i, s in enumerate(high):
                trigger = s.get('trigger', '')
                print(f"      #{i+1}: ωyz={s['peak_omega_yz']:.1f} → {s['speed_kmh']:.1f}km/h, 延迟={s['latency_ms']:.0f}ms [{trigger}]")
            print(f"      均值={np.mean(speeds):.1f}km/h, σ={np.std(speeds):.1f}, 延迟均={np.mean(latencies):.0f}ms")
        else:
            print(f"    真实击球(ω>35): 0次")
        
        print(f"    轻挥(ω≤35): {len(low)}次", end="")
        if low:
            lo_speeds = [s['speed_kmh'] for s in low]
            print(f", 均速={np.mean(lo_speeds):.1f}km/h")
        else:
            print()
