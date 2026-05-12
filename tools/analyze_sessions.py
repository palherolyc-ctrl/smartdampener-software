#!/usr/bin/env python3
"""分析所有测试数据，诊断速度不一致问题"""
import pandas as pd
import numpy as np
from pathlib import Path

GYRO_SENS = 0.140
DEG_TO_RAD = 3.14159265 / 180
RADIUS_DEFAULT = 0.515

base = Path('test data')

print("=" * 80)
print("  5 段练习数据综合分析")
print("=" * 80)

sessions = ['115132', '171739', '171954', '172451', '172648']
all_hits = []

for sid in sessions:
    pf = base / f'practice_{sid[:8]}_{sid}.csv'
    if not pf.exists():
        pf = base / f'practice_20260328_{sid}.csv'
    df = pd.read_csv(pf)
    df['session'] = sid
    all_hits.append(df)
    
    speeds = df['Speed_kmh'].values
    omegas = df['Omega_Total'].values
    
    # 检查 speed / omega 比率推断实际使用的半径
    ratios = speeds / omegas
    avg_ratio = np.mean(ratios)
    inferred_radius = avg_ratio / 3.6
    
    print(f"\n--- Session {sid} ({len(df)} 拍) ---")
    print(f"  速度范围: {speeds.min():.1f} ~ {speeds.max():.1f} km/h")
    print(f"  角速度范围: {omegas.min():.1f} ~ {omegas.max():.1f} rad/s")
    print(f"  speed/omega 比率: {avg_ratio:.3f} → 推断半径 = {inferred_radius:.3f}m")
    
    # 分析击球方向 (omega_y 正负)
    wy = df['Omega_Y'].values
    pos_wy = df[df['Omega_Y'] > 0]
    neg_wy = df[df['Omega_Y'] < 0]
    
    if len(pos_wy) > 0 and len(neg_wy) > 0:
        avg_pos = pos_wy['Speed_kmh'].mean()
        avg_neg = neg_wy['Speed_kmh'].mean()
        print(f"  ωy>0 (正向): {len(pos_wy)}拍, 平均速度={avg_pos:.1f} km/h")
        print(f"  ωy<0 (反向): {len(neg_wy)}拍, 平均速度={avg_neg:.1f} km/h")
        if abs(avg_pos - avg_neg) > 30:
            print(f"  ⚠️ 两个方向速度差距巨大! ({abs(avg_pos-avg_neg):.0f} km/h)")
    
    # 逐拍打印
    for _, hit in df.iterrows():
        direction = "→" if hit['Omega_Y'] > 0 else "←"
        drop = "🔻" if hit.get('HasRacketDrop', False) else "  "
        print(f"    #{int(hit['Index']):2d}  {hit['Speed_kmh']:6.1f} km/h  "
              f"ωy={hit['Omega_Y']:+7.2f}  ωz={hit['Omega_Z']:+7.2f}  "
              f"ω_total={hit['Omega_Total']:6.2f}  {direction} {drop}")

# 汇总分析
print("\n" + "=" * 80)
print("  关键发现")
print("=" * 80)

all_df = pd.concat(all_hits, ignore_index=True)
total_hits = len(all_df)
pos_df = all_df[all_df['Omega_Y'] > 0]
neg_df = all_df[all_df['Omega_Y'] < 0]

print(f"\n总击球数: {total_hits}")
print(f"ωy>0 (正向旋转): {len(pos_df)}拍, 速度 {pos_df['Speed_kmh'].min():.1f}~{pos_df['Speed_kmh'].max():.1f}, 平均 {pos_df['Speed_kmh'].mean():.1f} km/h")
print(f"ωy<0 (反向旋转): {len(neg_df)}拍, 速度 {neg_df['Speed_kmh'].min():.1f}~{neg_df['Speed_kmh'].max():.1f}, 平均 {neg_df['Speed_kmh'].mean():.1f} km/h")

# 检查: omega_total 和 sqrt(wy^2+wz^2) 是否一致
all_df['omega_check'] = np.sqrt(all_df['Omega_Y']**2 + all_df['Omega_Z']**2)
all_df['omega_diff'] = abs(all_df['omega_check'] - all_df['Omega_Total'])
print(f"\nomega_total vs sqrt(ωy²+ωz²) 一致性检查:")
print(f"  最大误差: {all_df['omega_diff'].max():.4f} rad/s")
print(f"  平均误差: {all_df['omega_diff'].mean():.4f} rad/s")

# 推断半径
all_df['ratio'] = all_df['Speed_kmh'] / all_df['Omega_Total']
print(f"\n推断实际使用半径: {all_df['ratio'].mean()/3.6:.4f}m (默认: {RADIUS_DEFAULT}m)")

# 看session 172648最详细 (最多数据)
print("\n\n--- Session 172648 时间线分析 (最大数据集) ---")
s5 = all_df[all_df['session'] == '172648'].copy()
ts = pd.to_datetime(s5['Timestamp'])
s5['seconds'] = (ts - ts.iloc[0]).dt.total_seconds()
for _, hit in s5.iterrows():
    direction = "正向(掉拍头)" if hit['Omega_Y'] > 0 else "反向(普通)"
    bar = "█" * int(hit['Speed_kmh'] / 5)
    print(f"  {hit['seconds']:6.0f}s  #{int(hit['Index']):2d}  {hit['Speed_kmh']:6.1f} km/h  {direction:12s}  {bar}")
