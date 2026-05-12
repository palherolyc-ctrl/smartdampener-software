#!/usr/bin/env python3
"""验证 ωy 反转：看一次完整发球中每一帧的6轴数据"""
import pandas as pd
import numpy as np
from pathlib import Path

GYRO_SENS = 0.140
DEG_TO_RAD = 3.14159265 / 180
ACCEL_SENS = 0.000488

def load(filepath):
    df = pd.read_csv(filepath)
    df.columns = [c.strip().lower() for c in df.columns]
    df = df.rename(columns={'time_ms': 't'})
    df['wx'] = df['gx'] * GYRO_SENS * DEG_TO_RAD
    df['wy'] = df['gy'] * GYRO_SENS * DEG_TO_RAD
    df['wz'] = df['gz'] * GYRO_SENS * DEG_TO_RAD
    df['w_yz'] = np.sqrt(df['wy']**2 + df['wz']**2)
    df['acc_x'] = df['ax'] * ACCEL_SENS
    df['acc_y'] = df['ay'] * ACCEL_SENS
    df['acc_z'] = df['az'] * ACCEL_SENS
    df['acc_mag'] = np.sqrt(df['acc_x']**2 + df['acc_y']**2 + df['acc_z']**2)
    return df

# ==========================================
# 1. 确认重复帧问题
# ==========================================
df = load('test data/rawdata_20260328_172648.csv')

# 检查连续帧是否有完全相同的传感器值
same_count = 0
for i in range(1, min(200, len(df))):
    if (df.iloc[i]['gx'] == df.iloc[i-1]['gx'] and 
        df.iloc[i]['gy'] == df.iloc[i-1]['gy'] and 
        df.iloc[i]['gz'] == df.iloc[i-1]['gz']):
        same_count += 1

print("=" * 90)
print("  0. 数据质量检查")
print("=" * 90)
print(f"  前200帧中连续重复帧: {same_count} / 199")
print(f"  实际采样率约: {1000 / (df['t'].diff().median() * 2):.0f} Hz (每个采样重复两帧)")

# 去重：只保留每对中的第一帧
df_unique = df.drop_duplicates(subset=['gx','gy','gz','ax','ay','az'], keep='first').reset_index(drop=True)
dt_unique = df_unique['t'].diff().median()
print(f"  去重后帧数: {len(df_unique)} (原 {len(df)}), 中位帧间隔: {dt_unique:.0f}ms")

# ==========================================
# 2. 找完整的高速挥拍段并逐帧打印
# ==========================================
print("\n" + "=" * 90)
print("  1. 完整高速挥拍的逐帧分析 (使用去重数据)")
print("=" * 90)

# 在去重数据上找 w_yz > 30 rad/s 的区域
above = df_unique['w_yz'] > 25
trans = np.diff(above.astype(int))
starts = np.where(trans == 1)[0]

swings_shown = 0
for s_idx in starts:
    # 向前扩展到 w_yz < 2 的安静帧
    start = s_idx
    while start > 0 and df_unique.iloc[start]['w_yz'] > 2:
        start -= 1
    start = max(0, start - 5)  # 再多留5帧上下文
    
    # 向后扩展到 w_yz < 2 的安静帧
    end = s_idx
    while end < len(df_unique) - 1 and df_unique.iloc[end]['w_yz'] > 2:
        end += 1
    end = min(len(df_unique) - 1, end + 5)
    
    seg = df_unique.iloc[start:end+1]
    peak_wyz = seg['w_yz'].max()
    
    if peak_wyz < 40:  # 只看明确的大挥拍
        continue
    
    swings_shown += 1
    if swings_shown > 3:
        break
    
    peak_row = seg.loc[seg['w_yz'].idxmax()]
    
    print(f"\n  --- 挥拍 #{swings_shown}: 峰值 ωyz={peak_wyz:.1f} rad/s → {peak_wyz*0.68*3.6:.0f} km/h ---")
    print(f"  {'t(ms)':>8} │ {'ωy':>7} {'ωz':>7} {'ωyz':>7} │ {'ωx':>7} │ {'acc_mag':>7} │ 方向  波形ωyz                     ωy方向")
    print(f"  {'─'*8}─┼─{'─'*7}─{'─'*7}─{'─'*7}─┼─{'─'*7}─┼─{'─'*7}─┼─{'─'*50}")
    
    # 找到 ωy 的正负峰值
    wy_vals = seg['wy'].values
    wz_vals = seg['wz'].values
    wyz_vals = seg['w_yz'].values
    t_vals = seg['t'].values
    
    # ωy 反转点
    wy_sign = np.sign(wy_vals)
    sign_changes = np.where(np.diff(wy_sign) != 0)[0]
    
    for _, row in seg.iterrows():
        direction = "→" if row['wy'] > 0 else "←"
        bar_wyz = "█" * int(row['w_yz'] / 2)
        bar_wy = ""
        wy_bar_len = int(abs(row['wy']) / 2)
        if row['wy'] > 0:
            bar_wy = " " * 15 + "▓" * wy_bar_len
        else:
            pad = max(0, 15 - wy_bar_len)
            bar_wy = " " * pad + "░" * wy_bar_len
        
        is_peak = abs(row['w_yz'] - peak_wyz) < 0.5
        marker = " ◄◄ PEAK" if is_peak else ""
        
        # 加速度计冲击检测
        acc_spike = " 💥" if row['acc_mag'] > 2.5 else ""
        
        print(f"  {row['t']:8.0f} │ {row['wy']:+7.1f} {row['wz']:+7.1f} {row['w_yz']:7.1f} │ {row['wx']:+7.1f} │ {row['acc_mag']:7.2f} │ {direction}  {bar_wyz}{marker}{acc_spike}")

# ==========================================
# 3. 加速度计在击球瞬间的表现
# ==========================================
print("\n\n" + "=" * 90)
print("  2. 加速度计冲击分析：击球瞬间是否有明显冲击信号？")
print("=" * 90)

# 计算加速度jerk (帧间差分)
df_unique['acc_jerk'] = df_unique['acc_mag'].diff().abs() / (df_unique['t'].diff() / 1000)
df_unique['acc_jerk'] = df_unique['acc_jerk'].fillna(0)

# 在每个大挥拍段内找加速度变化最剧烈的点
above2 = df_unique['w_yz'] > 25
trans2 = np.diff(above2.astype(int))
starts2 = np.where(trans2 == 1)[0]

for s_idx in starts2[:5]:
    start = max(0, s_idx - 30)
    end = min(len(df_unique) - 1, s_idx + 60)
    seg = df_unique.iloc[start:end+1]
    
    if seg['w_yz'].max() < 40:
        continue
    
    peak_wyz_idx = seg['w_yz'].idxmax()
    peak_t = seg.loc[peak_wyz_idx, 't']
    
    # 找 ωy 反转点
    wy_vals = seg['wy'].values
    last_neg_idx = None
    first_pos_idx = None
    for i in range(len(wy_vals)):
        if wy_vals[i] < -5:
            last_neg_idx = i
        if wy_vals[i] > 5 and last_neg_idx is not None and first_pos_idx is None:
            first_pos_idx = i
    
    if last_neg_idx is not None and first_pos_idx is not None:
        reversal_t = seg.iloc[last_neg_idx:first_pos_idx+1]['t'].mean()
        
        # 在反转区域附近找加速度峰值
        reversal_zone = seg[(seg['t'] >= reversal_t - 200) & (seg['t'] <= reversal_t + 200)]
        if len(reversal_zone) > 0:
            max_acc = reversal_zone['acc_mag'].max()
            max_acc_t = reversal_zone.loc[reversal_zone['acc_mag'].idxmax(), 't']
            max_jerk = reversal_zone['acc_jerk'].max()
            
            # 对比：非反转区域的加速度
            non_rev = seg[(seg['t'] < reversal_t - 300) | (seg['t'] > reversal_t + 300)]
            bg_acc = non_rev['acc_mag'].mean() if len(non_rev) > 0 else 0
            
            print(f"\n  挥拍 t≈{peak_t:.0f}ms:")
            print(f"    ωy 反转区域: t≈{reversal_t:.0f}ms")
            print(f"    反转区±200ms内 加速度峰值: {max_acc:.2f}g (发生在 t={max_acc_t:.0f}ms)")
            print(f"    背景加速度均值: {bg_acc:.2f}g")
            print(f"    反转区加速度jerk峰值: {max_jerk:.1f} g/s")
            print(f"    冲击倍数: {max_acc/bg_acc:.1f}x" if bg_acc > 0 else "    N/A")

# ==========================================
# 4. 用点积验证方向反转
# ==========================================
print("\n\n" + "=" * 90)
print("  3. 点积分析：(peakωy, peakωz) · (currentωy, currentωz) < 0 时即方向反转")
print("=" * 90)

above3 = df_unique['w_yz'] > 25
trans3 = np.diff(above3.astype(int))
starts3 = np.where(trans3 == 1)[0]
shown = 0

for s_idx in starts3:
    start = max(0, s_idx - 20)
    end = min(len(df_unique) - 1, s_idx + 80)
    seg = df_unique.iloc[start:end+1].copy()
    
    if seg['w_yz'].max() < 40:
        continue
    
    shown += 1
    if shown > 5:
        break
    
    # 模拟算法状态机：跟踪 peak，检查点积
    peak_wy = 0
    peak_wz = 0
    peak_wyz = 0
    in_swing = False
    
    print(f"\n  挥拍段 #{shown}:")
    
    for _, row in seg.iterrows():
        w_yz = row['w_yz']
        wy = row['wy']
        wz = row['wz']
        
        if not in_swing and w_yz > 5:
            in_swing = True
            peak_wy = wy
            peak_wz = wz
            peak_wyz = w_yz
            continue
        
        if not in_swing:
            continue
            
        if w_yz > peak_wyz:
            peak_wy = wy
            peak_wz = wz
            peak_wyz = w_yz
            continue
        
        # 计算当前帧与峰值的点积
        dot = peak_wy * wy + peak_wz * wz
        
        if dot < 0 and w_yz > 5:  # 方向反转且角速度仍然显著
            speed_at_peak = peak_wyz * 0.68 * 3.6
            speed_if_continue = w_yz * 0.68 * 3.6
            
            # 继续追踪：找后续最大值
            remaining = seg.loc[_ + 1:]  # approximate
            max_after = remaining['w_yz'].max() if len(remaining) > 0 else 0
            speed_max_after = max_after * 0.68 * 3.6
            
            print(f"    反转前峰值: ωyz={peak_wyz:.1f} rad/s, ωy={peak_wy:+.1f}, ωz={peak_wz:+.1f} → {speed_at_peak:.0f} km/h")
            print(f"    反转帧:     ωyz={w_yz:.1f} rad/s, ωy={wy:+.1f}, wz={wz:+.1f}, 点积={dot:.1f}")
            print(f"    反转后最大: ωyz={max_after:.1f} rad/s → {speed_max_after:.0f} km/h")
            print(f"    ⇒ 如果在反转点确认击球: {speed_at_peak:.0f} km/h")
            print(f"    ⇒ 如果不处理继续追踪:   {speed_max_after:.0f} km/h")
            break
