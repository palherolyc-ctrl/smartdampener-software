#!/usr/bin/env python3
"""深入分析：为什么同方向击球会出现两种 ωy 符号和巨大速度差距"""
import pandas as pd
import numpy as np
from pathlib import Path

GYRO_SENS = 0.140
DEG_TO_RAD = 3.14159265 / 180
RADIUS = 0.68  # 从数据推断的实际半径

def load(filepath):
    df = pd.read_csv(filepath)
    df.columns = [c.strip().lower() for c in df.columns]
    df = df.rename(columns={'time_ms': 't'})
    df['wy'] = df['gy'] * GYRO_SENS * DEG_TO_RAD
    df['wz'] = df['gz'] * GYRO_SENS * DEG_TO_RAD
    df['wx'] = df['gx'] * GYRO_SENS * DEG_TO_RAD
    df['w_yz'] = np.sqrt(df['wy']**2 + df['wz']**2)
    return df

# 用最大数据集 (172648) 做时域分析
df = load('test data/rawdata_20260328_172648.csv')

# 找到所有 omega_yz 超过 20 rad/s 的区域 (明确的挥拍)
threshold = 15
above = df['w_yz'] > threshold
transitions = np.diff(above.astype(int))
starts = np.where(transitions == 1)[0]
ends = np.where(transitions == -1)[0]

if len(ends) < len(starts):
    ends = np.append(ends, len(df) - 1)
if len(starts) > 0 and len(ends) > 0 and ends[0] < starts[0]:
    ends = ends[1:]

print("=" * 90)
print("  挥拍时域分析：每次挥拍中 ωy/ωz 的方向变化")
print("=" * 90)
print(f"  共找到 {min(len(starts), len(ends))} 个超过 {threshold} rad/s 的区域")
print()

for i in range(min(len(starts), len(ends))):
    s, e = starts[i], ends[i]
    # 扩展窗口：前后各加 500ms
    t_start = df['t'].iloc[s] - 500
    t_end = df['t'].iloc[e] + 500
    seg = df[(df['t'] >= t_start) & (df['t'] <= t_end)].copy()
    
    if len(seg) < 5:
        continue
    
    # 在这个扩展窗口内找到 omega_yz 的所有局部峰值
    w_yz = seg['w_yz'].values
    wy = seg['wy'].values
    wz = seg['wz'].values
    t = seg['t'].values
    
    # 找全局峰值
    peak_idx = np.argmax(w_yz)
    peak_w = w_yz[peak_idx]
    peak_t = t[peak_idx]
    peak_wy = wy[peak_idx]
    peak_wz = wz[peak_idx]
    
    # 检查这个区域是否有方向反转
    # 方向 = atan2(wz, wy) 在峰值附近
    # 更简单：看 wy 的符号变化
    wy_sign_changes = 0
    for j in range(1, len(wy)):
        if w_yz[j] > 5 and w_yz[j-1] > 5:  # 只看角速度较大的帧
            if wy[j] * wy[j-1] < 0:
                wy_sign_changes += 1
    
    # 在峰值前后分别找方向
    # 峰值前的主导方向
    pre_peak = seg.iloc[:peak_idx]
    post_peak = seg.iloc[peak_idx:]
    
    pre_wy_mean = pre_peak[pre_peak['w_yz'] > 5]['wy'].mean() if len(pre_peak[pre_peak['w_yz'] > 5]) > 0 else 0
    post_wy_mean = post_peak[post_peak['w_yz'] > 5]['wy'].mean() if len(post_peak[post_peak['w_yz'] > 5]) > 0 else 0
    
    direction = "→ ωy+" if peak_wy > 0 else "← ωy-"
    speed = peak_w * RADIUS * 3.6
    
    # 检查在更大窗口内是否有第二个峰
    # 向前/后 1000ms 搜索另一个方向的峰值
    wide_seg = df[(df['t'] >= t_start - 500) & (df['t'] <= t_end + 500)]
    
    # 找到两个方向的各自峰值
    pos_wy_frames = wide_seg[wide_seg['wy'] > 5]
    neg_wy_frames = wide_seg[wide_seg['wy'] < -5]
    
    peak_pos = pos_wy_frames['w_yz'].max() if len(pos_wy_frames) > 0 else 0
    peak_neg = neg_wy_frames['w_yz'].max() if len(neg_wy_frames) > 0 else 0
    
    has_both = peak_pos > 10 and peak_neg > 10
    
    print(f"  挥拍 #{i+1}: t={peak_t:.0f}ms, 峰值ωyz={peak_w:.1f} rad/s → {speed:.0f} km/h")
    print(f"    峰值处 ωy={peak_wy:+.1f}, ωz={peak_wz:+.1f}  {direction}")
    print(f"    ωy符号变化: {wy_sign_changes}次, 峰前ωy均值={pre_wy_mean:+.1f}, 峰后ωy均值={post_wy_mean:+.1f}")
    if has_both:
        print(f"    ⚠️ 该窗口内存在双方向峰值: ωy+方向峰值={peak_pos:.1f}, ωy-方向峰值={peak_neg:.1f}")
    print()

# ==========================================
# 关键分析：抽取一个完整发球周期的波形
# ==========================================
print("\n" + "=" * 90)
print("  完整发球周期波形分析")
print("=" * 90)

# 找 practice 中相邻的 ωy+ 和 ωy- 击球对
practice = pd.read_csv('test data/practice_20260328_172648.csv')

# 找 ωy+ (高速) 击球，向前后扩展窗口看完整运动
for idx, row in practice.iterrows():
    if row['Omega_Y'] > 0 and row['Speed_kmh'] > 120:
        hit_time_iso = row['Timestamp']
        # 计算相对于 session 开始的时间
        # practice 中第一拍的时间
        first_hit = pd.to_datetime(practice['Timestamp'].iloc[0])
        this_hit = pd.to_datetime(hit_time_iso)
        rel_seconds = (this_hit - first_hit).total_seconds()
        rel_ms = rel_seconds * 1000
        
        # 在原始数据中找这个时间附近的数据 (±2000ms)
        # 注意：rawdata 的时间是相对于练习开始的
        seg = df[(df['t'] >= rel_ms - 2000) & (df['t'] <= rel_ms + 2000)]
        
        if len(seg) < 20:
            continue
        
        print(f"\n  击球 #{int(row['Index'])} (practice: {row['Speed_kmh']} km/h, ωy={row['Omega_Y']:+.1f})")
        print(f"  练习相对时刻: {rel_seconds:.1f}s, 原始数据窗口: {seg['t'].iloc[0]:.0f} ~ {seg['t'].iloc[-1]:.0f}ms")
        print(f"  {'时间ms':>8s}  {'ωy':>7s}  {'ωz':>7s}  {'ωyz':>7s}  {'方向':>6s}  波形")
        
        for _, f in seg.iterrows():
            bar_len = int(abs(f['w_yz']) / 2)
            direction = "→" if f['wy'] > 0 else "←"
            bar = "█" * bar_len
            marker = ""
            if abs(f['w_yz'] - seg['w_yz'].max()) < 0.5:
                marker = " ◄ PEAK"
            print(f"  {f['t']:8.0f}  {f['wy']:+7.1f}  {f['wz']:+7.1f}  {f['w_yz']:7.1f}  {direction:>6s}  {bar}{marker}")
        
        break  # 只分析第一个

# ==========================================
# 统计：每次挥拍是否都有两个峰（方向不同）
# ==========================================
print("\n" + "=" * 90)
print("  关键统计：挥拍中是否存在方向相反的两个角速度峰值")
print("=" * 90)

# 对所有超过 5 rad/s 的连续区域进行分析
threshold_low = 5
above2 = df['w_yz'] > threshold_low
trans2 = np.diff(above2.astype(int))
starts2 = np.where(trans2 == 1)[0]
ends2 = np.where(trans2 == -1)[0]
if len(ends2) < len(starts2):
    ends2 = np.append(ends2, len(df) - 1)
if len(starts2) > 0 and len(ends2) > 0 and ends2[0] < starts2[0]:
    ends2 = ends2[1:]

# 合并间距 < 500ms 的区域（同一次挥拍的不同阶段）
merged = []
for i in range(min(len(starts2), len(ends2))):
    s, e = starts2[i], ends2[i]
    if merged and df['t'].iloc[s] - df['t'].iloc[merged[-1][1]] < 500:
        merged[-1] = (merged[-1][0], e)
    else:
        merged.append((s, e))

print(f"  合并后挥拍段数: {len(merged)}")

two_phase_count = 0
single_phase_count = 0
for s, e in merged:
    seg = df.iloc[s:e+1]
    if seg['w_yz'].max() < 15:  # 忽略小幅运动
        continue
    
    # 找峰值
    peak_idx = seg['w_yz'].idxmax()
    peak_wy = seg.loc[peak_idx, 'wy']
    peak_wz = seg.loc[peak_idx, 'wz']
    
    # 检查该区域是否有ωy符号反转且两侧都有显著角速度
    pos_max = seg[seg['wy'] > 2]['w_yz'].max() if len(seg[seg['wy'] > 2]) > 0 else 0
    neg_max = seg[seg['wy'] < -2]['w_yz'].max() if len(seg[seg['wy'] < -2]) > 0 else 0
    
    if pos_max > 10 and neg_max > 10:
        two_phase_count += 1
        # 哪个方向的峰值更高？
        dominant = "ωy+" if pos_max > neg_max else "ωy-"
        print(f"    双相挥拍: t≈{seg['t'].iloc[0]:.0f}ms, ωy+峰={pos_max:.1f}, ωy-峰={neg_max:.1f}, 主导={dominant}")
    else:
        single_phase_count += 1

print(f"\n  双相挥拍（含方向反转）: {two_phase_count}")
print(f"  单相挥拍（方向一致）: {single_phase_count}")
