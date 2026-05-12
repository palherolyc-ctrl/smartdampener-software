#!/usr/bin/env python3
"""
比较不同峰值抓取策略的效果
策略1: v1.1.1 原版 (20%下降 + 3帧确认)
策略2: 提高下降比例到40%
策略3: 要求ωyz回落到绝对阈值以下才确认（swing-end策略）
策略4: 最小挥拍持续时间 + 20%下降
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from test_analysis import load_raw_csv, SWING_THRESHOLD, MEDIAN_WINDOW, MIN_SPEED_KMH
from pathlib import Path
import numpy as np
import pandas as pd

R = 0.30  # 新的默认半径

def detect_strategy(df, strategy, params={}):
    """通用检测，参数由策略决定"""
    timestamps = df['t'].values
    omega_yz = df['omega_yz'].values
    omega_y = df['omega_y'].values
    omega_z = df['omega_z'].values
    n = len(df)
    
    omega_yz_smooth = pd.Series(omega_yz).rolling(
        MEDIAN_WINDOW, center=True, min_periods=1).median().values
    
    drop_ratio = params.get('drop_ratio', 0.20)
    confirm_frames = params.get('confirm_frames', 3)
    swing_end_threshold = params.get('swing_end_threshold', SWING_THRESHOLD)
    min_swing_ms = params.get('min_swing_ms', 0)
    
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
            
            # 最小挥拍持续时间检查
            if min_swing_ms > 0 and (t - timestamps[swing_start_idx]) < min_swing_ms:
                continue
            
            if strategy == 'swing_end':
                # 策略3: ωyz回落到阈值以下
                if w < swing_end_threshold:
                    speed_kmh = peak_omega * R * 3.6
                    if speed_kmh >= MIN_SPEED_KMH:
                        serves.append({
                            'peak_idx': peak_idx,
                            'peak_omega_yz': peak_omega,
                            'speed_kmh': speed_kmh,
                            'peak_time_ms': timestamps[peak_idx],
                            'confirm_time_ms': t,
                            'latency_ms': t - timestamps[peak_idx],
                        })
                    state = 'COOLDOWN'
                    cooldown_start_t = t
            else:
                # 策略1/2/4: 比例下降 + 帧确认
                if peak_omega > 0 and (peak_omega - w) / peak_omega >= drop_ratio:
                    drop_confirm_count += 1
                    if drop_confirm_count >= confirm_frames:
                        speed_kmh = peak_omega * R * 3.6
                        if speed_kmh >= MIN_SPEED_KMH:
                            serves.append({
                                'peak_idx': peak_idx,
                                'peak_omega_yz': peak_omega,
                                'speed_kmh': speed_kmh,
                                'peak_time_ms': timestamps[peak_idx],
                                'confirm_time_ms': t,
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

# 测试所有文件
data_dir = Path('test data')
files = sorted(data_dir.glob('rawdata_*.csv'))

strategies = [
    ('v1.1.1原版', 'drop', {'drop_ratio': 0.20, 'confirm_frames': 3}),
    ('下降40%+3帧', 'drop', {'drop_ratio': 0.40, 'confirm_frames': 3}),
    ('下降20%+5帧', 'drop', {'drop_ratio': 0.20, 'confirm_frames': 5}),
    ('swing-end(ωyz<5)', 'swing_end', {'swing_end_threshold': 5}),
    ('swing-end(ωyz<10)', 'swing_end', {'swing_end_threshold': 10}),
    ('最小150ms+20%下降', 'drop', {'drop_ratio': 0.20, 'confirm_frames': 3, 'min_swing_ms': 150}),
]

# 只用有明显击球的文件
target_files = ['rawdata_20260328_115132.csv', 'rawdata_20260328_172648.csv', 'rawdata_20260328_172451.csv']

for fname in target_files:
    fpath = data_dir / fname
    if not fpath.exists():
        continue
    
    df = load_raw_csv(fpath)
    
    print(f"\n{'='*100}")
    print(f"  {fname} (R={R}m)")
    print(f"{'='*100}")
    
    for name, stype, params in strategies:
        serves = detect_strategy(df, stype, params)
        
        if not serves:
            print(f"\n  [{name}]: 无检测")
            continue
        
        speeds = [s['speed_kmh'] for s in serves]
        latencies = [s['latency_ms'] for s in serves]
        omegas = [s['peak_omega_yz'] for s in serves]
        
        print(f"\n  [{name}]: {len(serves)}次击球")
        print(f"    {'#':>3}  {'ωyz':>6}  {'速度':>7}  {'确认延迟':>8}")
        for i, s in enumerate(serves):
            print(f"    {i+1:3d}  {s['peak_omega_yz']:6.1f}  {s['speed_kmh']:6.1f}  {s['latency_ms']:7.0f}ms")
        print(f"    ─────────────────────────────────")
        print(f"    均值: {np.mean(speeds):.1f}km/h, 标准差: {np.std(speeds):.1f}, "
              f"范围: {min(speeds):.1f}~{max(speeds):.1f}, 延迟均值: {np.mean(latencies):.0f}ms")
