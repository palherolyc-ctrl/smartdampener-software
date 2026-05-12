#!/usr/bin/env python3
"""Debug script to analyze raw data and diagnose speed detection issues."""
import pandas as pd
import numpy as np
import sys
from pathlib import Path

GYRO_SENS = 0.140
DEG_TO_RAD = 3.14159265 / 180
RADIUS = 0.515

def analyze_file(filepath):
    df = pd.read_csv(filepath)
    df.columns = [c.strip().lower() for c in df.columns]
    df = df.rename(columns={'time_ms': 't'})

    df['omega_y'] = df['gy'] * GYRO_SENS * DEG_TO_RAD
    df['omega_z'] = df['gz'] * GYRO_SENS * DEG_TO_RAD
    df['omega_yz'] = np.sqrt(df['omega_y']**2 + df['omega_z']**2)

    smooth = pd.Series(df['omega_yz'].values).rolling(3, center=True, min_periods=1).median().values

    print(f"\n=== {Path(filepath).name} ===")
    print(f"帧数: {len(df)}, 时间: {df['t'].iloc[0]:.0f} ~ {df['t'].iloc[-1]:.0f}ms")
    print(f"Raw max omega_yz: {df['omega_yz'].max():.2f} rad/s")
    print(f"Smoothed max omega_yz: {smooth.max():.2f} rad/s")

    # Find all excursions above threshold
    above = smooth > 5.0
    transitions = np.diff(above.astype(int))
    starts = np.where(transitions == 1)[0]
    print(f"阈值穿越(>5 rad/s): {len(starts)} 次")

    for i, s in enumerate(starts[:20]):
        end = s + 1
        while end < len(smooth) and smooth[end] > 5.0:
            end += 1
        seg = smooth[s:end]
        peak_val = seg.max()
        peak_local = np.argmax(seg)
        peak_idx = s + peak_local
        peak_t = df['t'].iloc[peak_idx]
        speed = peak_val * RADIUS * 3.6
        duration_frames = end - s

        # Check drop ratio from peak
        if peak_local < len(seg) - 1:
            post_peak = seg[peak_local:]
            min_after = post_peak.min()
            drop_pct = (peak_val - min_after) / peak_val * 100
        else:
            drop_pct = 0

        # Check if 3 consecutive frames stay below 80% of peak
        confirm_count = 0
        max_confirm = 0
        for j in range(peak_local + 1, len(seg)):
            ratio = (peak_val - seg[j]) / peak_val
            if ratio >= 0.20:
                confirm_count += 1
                max_confirm = max(max_confirm, confirm_count)
            else:
                confirm_count = 0

        marker = " ★" if speed >= 40 and max_confirm >= 3 else " ✗"
        print(f"  #{i+1}: t={peak_t:.0f}ms, peak={peak_val:.1f}rad/s -> {speed:.1f}km/h, "
              f"持续{duration_frames}帧, 最大下降={drop_pct:.0f}%, 连续确认={max_confirm}{marker}")


files = [
    'test data/rawdata_20260328_115132.csv',
    'test data/rawdata_20260328_171739.csv',
    'test data/rawdata_20260328_171954.csv',
    'test data/rawdata_20260328_172451.csv',
    'test data/rawdata_20260328_172648.csv',
]

for f in files:
    analyze_file(f)
