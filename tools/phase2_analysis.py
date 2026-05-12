#!/usr/bin/env python3
"""
深入分析：如果击球在Phase2，为什么150km/h不对？
探究旋转中心偏移、有效半径、陀螺仪饱和等可能原因
"""
import pandas as pd
import numpy as np
from pathlib import Path

GYRO_SENS = 0.140        # dps/LSB
DEG_TO_RAD = np.pi / 180
ACCEL_SENS = 0.000488    # g/LSB
G = 9.81                 # m/s²
GYRO_SAT_RAW = 28000     # 陀螺仪饱和原始值

def load(filepath):
    df = pd.read_csv(filepath)
    df.columns = [c.strip().lower() for c in df.columns]
    df = df.rename(columns={'time_ms': 't'})
    df['wx'] = df['gx'] * GYRO_SENS * DEG_TO_RAD
    df['wy'] = df['gy'] * GYRO_SENS * DEG_TO_RAD
    df['wz'] = df['gz'] * GYRO_SENS * DEG_TO_RAD
    df['w_yz'] = np.sqrt(df['wy']**2 + df['wz']**2)
    df['w_total'] = np.sqrt(df['wx']**2 + df['wy']**2 + df['wz']**2)
    df['acc_x'] = df['ax'] * ACCEL_SENS * G  # m/s²
    df['acc_y'] = df['ay'] * ACCEL_SENS * G
    df['acc_z'] = df['az'] * ACCEL_SENS * G
    df['acc_mag'] = np.sqrt(df['acc_x']**2 + df['acc_y']**2 + df['acc_z']**2)
    df['acc_mag_g'] = df['acc_mag'] / G
    return df

# 去重
def dedup(df):
    return df.drop_duplicates(subset=['gx','gy','gz','ax','ay','az'], keep='first').reset_index(drop=True)

df_raw = load('test data/rawdata_20260328_172648.csv')
df = dedup(df_raw)
dt_ms = df['t'].diff().median()
print(f"去重后帧数: {len(df)}, 帧间隔: {dt_ms:.0f}ms")

# ══════════════════════════════════════════════════════════════
# 1. 陀螺仪饱和检查
# ══════════════════════════════════════════════════════════════
print("\n" + "="*90)
print("  1. 陀螺仪饱和检查 (原始值 > ±28000 = 接近 ±4000dps 满量程)")
print("="*90)

df_raw2 = pd.read_csv('test data/rawdata_20260328_172648.csv')
df_raw2.columns = [c.strip().lower() for c in df_raw2.columns]
df_raw2 = df_raw2.rename(columns={'time_ms': 't'})
df_raw2_unique = df_raw2.drop_duplicates(subset=['gx','gy','gz','ax','ay','az'], keep='first').reset_index(drop=True)

max_gx = df_raw2_unique['gx'].abs().max()
max_gy = df_raw2_unique['gy'].abs().max()
max_gz = df_raw2_unique['gz'].abs().max()
print(f"  |gx|_max = {max_gx} (饱和阈值: {GYRO_SAT_RAW}), {'⚠️ 接近饱和!' if max_gx > GYRO_SAT_RAW*0.9 else '正常'}")
print(f"  |gy|_max = {max_gy} (饱和阈值: {GYRO_SAT_RAW}), {'⚠️ 接近饱和!' if max_gy > GYRO_SAT_RAW*0.9 else '正常'}")
print(f"  |gz|_max = {max_gz} (饱和阈值: {GYRO_SAT_RAW}), {'⚠️ 接近饱和!' if max_gz > GYRO_SAT_RAW*0.9 else '正常'}")

# 找接近饱和的帧
sat_threshold = GYRO_SAT_RAW * 0.85
sat_frames = df_raw2_unique[(df_raw2_unique['gx'].abs() > sat_threshold) | 
                             (df_raw2_unique['gy'].abs() > sat_threshold) | 
                             (df_raw2_unique['gz'].abs() > sat_threshold)]
print(f"  接近饱和(>85%量程)的帧数: {len(sat_frames)} / {len(df_raw2_unique)}")

if len(sat_frames) > 0:
    print(f"\n  接近饱和的帧:")
    for _, r in sat_frames.iterrows():
        wy = r['gy'] * GYRO_SENS * DEG_TO_RAD
        wz = r['gz'] * GYRO_SENS * DEG_TO_RAD
        wyz = np.sqrt(wy**2 + wz**2)
        print(f"    t={r['t']:.0f}ms: gx={r['gx']:+6.0f}, gy={r['gy']:+6.0f}, gz={r['gz']:+6.0f} → ωyz={wyz:.1f} rad/s")

# ══════════════════════════════════════════════════════════════
# 2. 完整挥拍的 ωy, ωz 分阶段分析
# ══════════════════════════════════════════════════════════════
print("\n\n" + "="*90)
print("  2. 完整挥拍分阶段运动学分析")
print("="*90)

# 找高速挥拍段
above = df['w_yz'] > 25
trans = np.diff(above.astype(int))
starts = np.where(trans == 1)[0]
swing_count = 0

for s_idx in starts:
    # 从安静到高速的完整范围
    start = s_idx
    while start > 0 and df.iloc[start]['w_yz'] > 1:
        start -= 1
    start = max(0, start - 3)
    
    end = s_idx
    while end < len(df) - 1 and df.iloc[end]['w_yz'] > 1:
        end += 1
    end = min(len(df) - 1, end + 3)
    
    seg = df.iloc[start:end+1]
    peak_wyz = seg['w_yz'].max()
    
    if peak_wyz < 40:
        continue
    
    swing_count += 1
    if swing_count > 3:
        break
    
    peak_idx = seg['w_yz'].idxmax()
    peak_row = seg.loc[peak_idx]
    
    print(f"\n  ─── 挥拍 #{swing_count}: ωyz峰值 = {peak_wyz:.1f} rad/s ───")
    
    # 找 phase 分界点：ωy 或 ωz 过零点（在高速区域内）
    wy = seg['wy'].values
    wz = seg['wz'].values
    wyz = seg['w_yz'].values
    t = seg['t'].values
    acc_mag = seg['acc_mag_g'].values
    
    # 找到 ωyz 峰值在段内的位置
    peak_pos = np.argmax(wyz)
    
    # Phase1: 峰值前的局部最大值
    phase1_peak_wyz = 0
    phase1_peak_pos = 0
    phase1_peak_wy = 0
    phase1_peak_wz = 0
    
    # 找 phase1 的局部峰值：在 ωyz 全局峰值之前，ωy 符号不同于全局峰值处
    peak_wy_sign = np.sign(wy[peak_pos])
    
    for j in range(peak_pos):
        if wyz[j] > phase1_peak_wyz and np.sign(wy[j]) != peak_wy_sign:
            phase1_peak_wyz = wyz[j]
            phase1_peak_pos = j
            phase1_peak_wy = wy[j]
            phase1_peak_wz = wz[j]
    
    # wz 也找一下反转前的峰
    phase1_wz_peak_wyz = 0
    phase1_wz_peak_pos = 0
    peak_wz_sign = np.sign(wz[peak_pos])
    for j in range(peak_pos):
        if wyz[j] > phase1_wz_peak_wyz and np.sign(wz[j]) != peak_wz_sign:
            phase1_wz_peak_wyz = wyz[j]
            phase1_wz_peak_pos = j
    
    print(f"\n  Phase1 (ωy方向反转前) 峰值:")
    print(f"    ωyz = {phase1_peak_wyz:.1f} rad/s (ωy={phase1_peak_wy:+.1f}, ωz={phase1_peak_wz:+.1f})")
    print(f"    × R=0.68m → {phase1_peak_wyz*0.68*3.6:.0f} km/h")
    print(f"    × R=0.515m → {phase1_peak_wyz*0.515*3.6:.0f} km/h")
    
    print(f"\n  Phase2 (全局峰值, ωyz最大):")
    print(f"    ωyz = {peak_wyz:.1f} rad/s (ωy={wy[peak_pos]:+.1f}, ωz={wz[peak_pos]:+.1f})")
    print(f"    × R=0.68m → {peak_wyz*0.68*3.6:.0f} km/h")
    print(f"    × R=0.515m → {peak_wyz*0.515*3.6:.0f} km/h")
    
    # ══════════════════════════════════════════════════════════════
    # 3. 尝试从向心加速度估算有效旋转半径
    # ══════════════════════════════════════════════════════════════
    # a_centripetal ≈ ω² × R → R ≈ a / ω²
    # 注意：加速度包含重力和切向分量，这只是粗略估算
    print(f"\n  加速度计估算有效半径 (R ≈ a / ω²):")
    
    # 取 Phase2 峰值附近几帧
    peak_zone_start = max(0, peak_pos - 2)
    peak_zone_end = min(len(seg) - 1, peak_pos + 2)
    
    for j in range(peak_zone_start, peak_zone_end + 1):
        w = wyz[j]
        a = acc_mag[j] * G  # 转回 m/s²
        if w > 5:
            R_est = a / (w * w) if w > 0 else 0
            v_est = a / w if w > 0 else 0  # v = ω×R = a/ω (如果 a≈向心加速度)
            print(f"    帧 t={t[j]:.0f}: ωyz={w:.1f}, |a|={acc_mag[j]:.1f}g ({a:.0f} m/s²), "
                  f"R_est={R_est:.3f}m, v_est={v_est*3.6:.0f} km/h", end="")
            if acc_mag[j] > 15.5:
                print(" ⚠️ 加速度接近16g饱和!", end="")
            print()
    
    # Phase1 峰值附近
    if phase1_peak_wyz > 10:
        print(f"\n  Phase1峰值处:")
        p1_start = max(0, phase1_peak_pos - 1)
        p1_end = min(len(seg) - 1, phase1_peak_pos + 1)
        for j in range(p1_start, p1_end + 1):
            w = wyz[j]
            a = acc_mag[j] * G
            if w > 5:
                R_est = a / (w * w) if w > 0 else 0
                v_est = a / w if w > 0 else 0
                print(f"    帧 t={t[j]:.0f}: ωyz={w:.1f}, |a|={acc_mag[j]:.1f}g ({a:.0f} m/s²), "
                      f"R_est={R_est:.3f}m, v_est={v_est*3.6:.0f} km/h")

# ══════════════════════════════════════════════════════════════
# 4. 如果真实速度 ~60km/h，推算 Phase2 的有效半径
# ══════════════════════════════════════════════════════════════
print("\n\n" + "="*90)
print("  3. 反推有效半径：如果真实球速 ~60 km/h")
print("="*90)

above2 = df['w_yz'] > 25
trans2 = np.diff(above2.astype(int))
starts2 = np.where(trans2 == 1)[0]
shown = 0

for s_idx in starts2:
    start = max(0, s_idx - 20)
    end = min(len(df) - 1, s_idx + 60)
    seg = df.iloc[start:end+1]
    
    peak_wyz = seg['w_yz'].max()
    if peak_wyz < 40:
        continue
    
    shown += 1
    if shown > 5:
        break
    
    # Phase1 峰值（ωy<0 区域最大值，假设击球前）
    wy = seg['wy'].values
    wyz = seg['w_yz'].values
    peak_pos = np.argmax(wyz)
    peak_wy_sign = np.sign(wy[peak_pos])
    
    p1_peak = 0
    for j in range(peak_pos):
        if np.sign(wy[j]) != peak_wy_sign and wyz[j] > p1_peak:
            p1_peak = wyz[j]
    
    # 假设真实球速
    target_speeds = [50, 60, 70]  # km/h
    
    print(f"\n  挥拍 #{shown}: Phase2 ωyz峰值 = {peak_wyz:.1f} rad/s, Phase1 ωyz峰值 = {p1_peak:.1f} rad/s")
    for v_target in target_speeds:
        v_ms = v_target / 3.6
        R_needed = v_ms / peak_wyz
        print(f"    如果球速={v_target} km/h → Phase2 有效半径 R = {R_needed:.3f}m ({R_needed*100:.1f}cm)")
    
    if p1_peak > 5:
        for v_target in target_speeds:
            v_ms = v_target / 3.6
            R_needed = v_ms / p1_peak
            print(f"    如果球速={v_target} km/h → Phase1 有效半径 R = {R_needed:.3f}m ({R_needed*100:.1f}cm)")

# ══════════════════════════════════════════════════════════════
# 5. ωx 在各阶段的贡献 — 是否有被忽略的绕长轴旋转？
# ══════════════════════════════════════════════════════════════
print("\n\n" + "="*90)
print("  4. 三轴角速度在峰值附近的完整分布")
print("="*90)

above3 = df['w_yz'] > 25
trans3 = np.diff(above3.astype(int))
starts3 = np.where(trans3 == 1)[0]
shown2 = 0

for s_idx in starts3:
    start = max(0, s_idx - 10)
    end = min(len(df) - 1, s_idx + 50)
    seg = df.iloc[start:end+1]
    
    peak_wyz = seg['w_yz'].max()
    if peak_wyz < 40:
        continue
    
    shown2 += 1
    if shown2 > 2:
        break
    
    peak_idx = seg['w_yz'].idxmax()
    peak_r = seg.loc[peak_idx]
    
    print(f"\n  挥拍 #{shown2} 峰值帧:")
    print(f"    ωx = {peak_r['wx']:+.1f} rad/s ({abs(peak_r['wx'])*GYRO_SENS*DEG_TO_RAD/peak_wyz*100 if peak_wyz > 0 else 0:.0f}% 的 ωyz)")
    print(f"    ωy = {peak_r['wy']:+.1f} rad/s")
    print(f"    ωz = {peak_r['wz']:+.1f} rad/s")
    print(f"    ωyz = {peak_wyz:.1f} rad/s")
    print(f"    ω_total = {peak_r['w_total']:.1f} rad/s")
    print(f"    |a| = {peak_r['acc_mag_g']:.1f}g")
    
    # 角速度方向角
    theta = np.degrees(np.arctan2(peak_r['wy'], peak_r['wz']))
    print(f"    ωyz方向角: atan2(ωy,ωz) = {theta:.1f}°")

# ══════════════════════════════════════════════════════════════
# 6. 采样率对峰值捕获的影响
# ══════════════════════════════════════════════════════════════
print("\n\n" + "="*90)
print("  5. 采样率影响分析")
print("="*90)
print(f"  实际采样率: ~{1000/dt_ms:.0f} Hz (帧间隔 {dt_ms:.0f}ms)")
print(f"  Phase2 峰值区域持续时间（ωyz > 峰值80%）:")

above4 = df['w_yz'] > 25
trans4 = np.diff(above4.astype(int))
starts4 = np.where(trans4 == 1)[0]
shown3 = 0

for s_idx in starts4:
    start = max(0, s_idx - 5)
    end = min(len(df) - 1, s_idx + 50)
    seg = df.iloc[start:end+1]
    
    peak_wyz = seg['w_yz'].max()
    if peak_wyz < 40:
        continue
    
    shown3 += 1
    if shown3 > 5:
        break
    
    threshold_80 = peak_wyz * 0.8
    above_80 = seg[seg['w_yz'] >= threshold_80]
    
    if len(above_80) >= 2:
        duration = above_80['t'].iloc[-1] - above_80['t'].iloc[0]
        n_frames = len(above_80)
        print(f"    挥拍 #{shown3}: 峰值={peak_wyz:.1f}, >80%峰值区间: {duration:.0f}ms ({n_frames}帧)")
    else:
        print(f"    挥拍 #{shown3}: 峰值={peak_wyz:.1f}, >80%峰值区间: <1帧 ← 可能错过真正峰值")
