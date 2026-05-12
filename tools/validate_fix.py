#!/usr/bin/env python3
"""验证 v1.2 方向反转检测修复效果"""
import sys
import os
sys.path.insert(0, os.path.dirname(__file__))

from test_analysis import load_raw_csv, detect_serves, DEFAULT_RADIUS
from pathlib import Path
import numpy as np

GYRO_SENS = 0.140
DEG_TO_RAD = 3.14159265 / 180

data_dir = Path('test data')
files = sorted(data_dir.glob('rawdata_*.csv'))

print("=" * 80)
print("  v1.2 方向反转检测 — 验证结果")
print("=" * 80)
print(f"  使用半径: {DEFAULT_RADIUS}m")

for f in files:
    df = load_raw_csv(f)
    serves = detect_serves(df)
    
    if not serves:
        print(f"\n  {f.name}: 无检测到击球")
        continue
    
    speeds = [s['speed_kmh'] for s in serves]
    
    print(f"\n  {f.name}: {len(serves)} 次击球")
    print(f"  {'#':>4}  {'峰值ωyz':>8}  {'速度km/h':>9}  {'峰值时间':>10}  {'ωy@peak':>8}  {'ωz@peak':>8}")
    print(f"  {'─'*4}  {'─'*8}  {'─'*9}  {'─'*10}  {'─'*8}  {'─'*8}")
    
    for i, s in enumerate(serves):
        peak_i = s['peak_idx']
        wy = df['omega_y'].iloc[peak_i]
        wz = df['omega_z'].iloc[peak_i]
        print(f"  {i+1:4d}  {s['peak_omega_yz']:8.1f}  {s['speed_kmh']:9.1f}  {s['peak_time_ms']:10.0f}  {wy:+8.1f}  {wz:+8.1f}")
    
    print(f"  ───────────────────────────────────────────────────────────")
    print(f"  平均: {np.mean(speeds):.1f} km/h, 标准差: {np.std(speeds):.1f} km/h, 范围: {min(speeds):.1f} ~ {max(speeds):.1f} km/h")

# 也用 radius=0.68 算一次（用户实际配置）
print("\n\n" + "=" * 80)
print("  参考: 使用半径 0.68m（用户配置）时的速度")
print("=" * 80)

for f in files:
    df = load_raw_csv(f)
    serves = detect_serves(df)
    
    if not serves:
        continue
    
    speeds_068 = [s['peak_omega_yz'] * 0.68 * 3.6 for s in serves]
    
    print(f"\n  {f.name}: {len(serves)} 次击球")
    for i, s in enumerate(serves):
        speed_068 = s['peak_omega_yz'] * 0.68 * 3.6
        print(f"    #{i+1}: ωyz={s['peak_omega_yz']:.1f} rad/s → {speed_068:.1f} km/h (R=0.68m)")
    
    print(f"  平均: {np.mean(speeds_068):.1f} km/h, 标准差: {np.std(speeds_068):.1f}, 范围: {min(speeds_068):.1f} ~ {max(speeds_068):.1f}")
