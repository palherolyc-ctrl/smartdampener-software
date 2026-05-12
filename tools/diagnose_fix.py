#!/usr/bin/env python3
"""诊断：查看方向反转是否在不合适的时机触发"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from test_analysis import load_raw_csv, SWING_THRESHOLD, PEAK_DROP_RATIO, PEAK_CONFIRM_FRAMES, MEDIAN_WINDOW, DEFAULT_RADIUS, MIN_SPEED_KMH
from pathlib import Path
import numpy as np
import pandas as pd

data_dir = Path('test data')
files = sorted(data_dir.glob('rawdata_*.csv'))

for f in files:
    df = load_raw_csv(f)
    timestamps = df['t'].values
    omega_yz = df['omega_yz'].values
    omega_y = df['omega_y'].values
    omega_z = df['omega_z'].values
    n = len(df)

    omega_yz_smooth = pd.Series(omega_yz).rolling(
        MEDIAN_WINDOW, center=True, min_periods=1).median().values

    state = 'IDLE'
    swing_start_idx = -1
    peak_omega = 0.0
    peak_omega_y = 0.0
    peak_omega_z = 0.0
    peak_idx = -1
    cooldown_start_t = 0
    drop_confirm_count = 0
    events = []

    for i in range(n):
        t = timestamps[i]
        w = omega_yz_smooth[i]

        if state == 'IDLE':
            if w >= SWING_THRESHOLD:
                state = 'SWING'
                swing_start_idx = i
                peak_omega = w
                peak_omega_y = omega_y[i]
                peak_omega_z = omega_z[i]
                peak_idx = i
                drop_confirm_count = 0

        elif state == 'SWING':
            # 超时
            if t - timestamps[swing_start_idx] > 2000:
                events.append({'type': 'TIMEOUT', 't': t, 'peak': peak_omega,
                               'speed': peak_omega * DEFAULT_RADIUS * 3.6})
                state = 'IDLE'
                continue

            # 方向反转检测
            if peak_omega > SWING_THRESHOLD * 2:
                wy = omega_y[i]
                wz = omega_z[i]
                dot = peak_omega_y * wy + peak_omega_z * wz
                if dot < 0 and w > SWING_THRESHOLD:
                    speed = peak_omega * DEFAULT_RADIUS * 3.6
                    events.append({
                        'type': 'REVERSAL',
                        't': t,
                        'peak': peak_omega,
                        'speed': speed,
                        'dot': dot,
                        'passed': speed >= MIN_SPEED_KMH
                    })
                    state = 'COOLDOWN'
                    cooldown_start_t = t
                    continue

            if w > peak_omega:
                peak_omega = w
                peak_omega_y = omega_y[i]
                peak_omega_z = omega_z[i]
                peak_idx = i
                drop_confirm_count = 0
                continue

            if peak_omega > 0 and (peak_omega - w) / peak_omega >= PEAK_DROP_RATIO:
                drop_confirm_count += 1
                if drop_confirm_count < PEAK_CONFIRM_FRAMES:
                    continue
            else:
                drop_confirm_count = 0
                if t - timestamps[swing_start_idx] > 2000:
                    state = 'IDLE'
                continue

            if drop_confirm_count >= PEAK_CONFIRM_FRAMES:
                speed = peak_omega * DEFAULT_RADIUS * 3.6
                events.append({
                    'type': 'DROP',
                    't': t,
                    'peak': peak_omega,
                    'speed': speed,
                    'passed': speed >= MIN_SPEED_KMH
                })
                state = 'COOLDOWN'
                cooldown_start_t = t

        elif state == 'COOLDOWN':
            if t - cooldown_start_t >= 3000:
                state = 'IDLE'

    print(f"\n{'='*80}")
    print(f"  {f.name}: {len(events)} 个检测事件")
    print(f"{'='*80}")
    print(f"  {'类型':>10}  {'时间':>10}  {'峰值ωyz':>8}  {'速度km/h':>9}  {'dot':>10}  {'通过':>4}")
    for e in events:
        dot_str = f"{e.get('dot', 0):.0f}" if 'dot' in e else '-'
        passed = e.get('passed', '-')
        print(f"  {e['type']:>10}  {e['t']:10.0f}  {e['peak']:8.1f}  {e['speed']:9.1f}  {dot_str:>10}  {'✓' if passed == True else '✗' if passed == False else '-'}")

    rev_count = sum(1 for e in events if e['type'] == 'REVERSAL')
    drop_count = sum(1 for e in events if e['type'] == 'DROP')
    timeout_count = sum(1 for e in events if e['type'] == 'TIMEOUT')
    passed = sum(1 for e in events if e.get('passed') == True)
    filtered = sum(1 for e in events if e.get('passed') == False)
    print(f"  小结: 反转触发={rev_count}, 下降触发={drop_count}, 超时={timeout_count}, 通过={passed}, 被速度阈值过滤={filtered}")
