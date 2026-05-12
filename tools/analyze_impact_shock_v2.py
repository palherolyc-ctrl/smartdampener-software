"""
击球冲击分析 v2：直接从数据中分离冲击分量
==========================================
方法改进：
  不依赖理论向心力计算（旋转半径不确定），
  而是用数据驱动的方法检测冲击脉冲：
  
  1. 对加速度做低通平滑 → 挥拍加速度（平滑的向心+切向分量）
  2. 残差 = 原始 - 平滑 → 高频分量（冲击 + 噪声）
  3. 对比击球帧和非击球帧的高频残差
  4. 直接看原始数据的帧间差分，冲击会产生急剧突变
"""

import glob
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from scipy.signal import find_peaks, medfilt
from pathlib import Path

plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei']
plt.rcParams['axes.unicode_minus'] = False

GYRO_SENSITIVITY = 0.140
ACCEL_SENSITIVITY = 0.000488
DEG_TO_RAD = np.pi / 180
RADIUS = 0.30

DATA_DIR = Path(__file__).parent.parent / "test data"


def load_rawdata(filepath):
    df = pd.read_csv(filepath)
    df = df.drop_duplicates(subset=['Time_ms'], keep='last').reset_index(drop=True)
    df['gx_rad'] = df['GX'] * GYRO_SENSITIVITY * DEG_TO_RAD
    df['gy_rad'] = df['GY'] * GYRO_SENSITIVITY * DEG_TO_RAD
    df['gz_rad'] = df['GZ'] * GYRO_SENSITIVITY * DEG_TO_RAD
    df['ax_g'] = df['AX'] * ACCEL_SENSITIVITY
    df['ay_g'] = df['AY'] * ACCEL_SENSITIVITY
    df['az_g'] = df['AZ'] * ACCEL_SENSITIVITY
    df['omega_yz'] = np.sqrt(df['gy_rad']**2 + df['gz_rad']**2)
    df['omega_total'] = np.sqrt(df['gx_rad']**2 + df['gy_rad']**2 + df['gz_rad']**2)
    df['accel_mag'] = np.sqrt(df['ax_g']**2 + df['ay_g']**2 + df['az_g']**2)
    return df


def detect_hits(df, min_omega_yz=5.0, min_speed_kmh=40, radius=0.30):
    omega_yz = df['omega_yz'].values
    peaks, _ = find_peaks(omega_yz, height=min_omega_yz,
                          distance=int(3000 / 16), prominence=3.0)
    hits = []
    for p in peaks:
        speed_kmh = radius * omega_yz[p] * 3.6
        if speed_kmh >= min_speed_kmh:
            hits.append({'idx': p, 'time_ms': df['Time_ms'].iloc[p],
                         'omega_yz': omega_yz[p], 'speed_kmh': speed_kmh})
    return hits


def extract_high_freq_residual(signal, kernel_size=7):
    """提取高频残差：原始 - 中位数滤波"""
    smoothed = medfilt(signal, kernel_size=kernel_size)
    return signal - smoothed, smoothed


def analyze_impact_shock():
    """核心分析"""
    rawdata_files = sorted(glob.glob(str(DATA_DIR / "rawdata_*.csv")))
    
    all_hits_data = []
    for raw_file in rawdata_files:
        session_id = Path(raw_file).stem.replace("rawdata_", "")
        df = load_rawdata(raw_file)
        hits = detect_hits(df)
        for h in hits:
            all_hits_data.append((session_id, df, h))
    
    print(f"共加载 {len(all_hits_data)} 次击球\n")
    
    # ========== 分析 1: 全局高频残差 ==========
    pre, post = 50, 40
    
    # 收集数据
    accel_mag_profiles = []
    hf_residual_profiles = []  # 高频残差
    hf_ax_profiles = []
    hf_ay_profiles = []
    hf_az_profiles = []
    
    # 帧间差分
    diff1_profiles = []  # |a[i] - a[i-1]|
    diff1_ax_profiles = []
    diff1_ay_profiles = []
    diff1_az_profiles = []
    
    # 量程饱和分析
    saturated_at_hit = 0
    max_raw_at_hit = []
    
    for session_id, df, hit in all_hits_data:
        start = max(0, hit['idx'] - pre)
        end = min(len(df), hit['idx'] + post)
        w = df.iloc[start:end]
        
        if len(w) != pre + post:
            continue
        
        # 检查量程饱和（±16g → 原始值 ±16/0.000488 ≈ ±32787）
        raw_ax = df['AX'].iloc[start:end].values
        raw_ay = df['AY'].iloc[start:end].values
        raw_az = df['AZ'].iloc[start:end].values
        max_raw = max(np.max(np.abs(raw_ax[pre-3:pre+3])),
                      np.max(np.abs(raw_ay[pre-3:pre+3])),
                      np.max(np.abs(raw_az[pre-3:pre+3])))
        max_raw_at_hit.append(max_raw)
        if max_raw >= 32000:
            saturated_at_hit += 1
        
        # 各轴高频残差
        for vals, profiles in [
            (w['accel_mag'].values, hf_residual_profiles),
            (w['ax_g'].values, hf_ax_profiles),
            (w['ay_g'].values, hf_ay_profiles),
            (w['az_g'].values, hf_az_profiles),
        ]:
            hf, _ = extract_high_freq_residual(vals, kernel_size=5)
            profiles.append(hf)
        
        accel_mag_profiles.append(w['accel_mag'].values)
        
        # 帧间差分
        for vals, profiles in [
            (w['accel_mag'].values, diff1_profiles),
            (w['ax_g'].values, diff1_ax_profiles),
            (w['ay_g'].values, diff1_ay_profiles),
            (w['az_g'].values, diff1_az_profiles),
        ]:
            d1 = np.abs(np.diff(vals))
            d1_padded = np.concatenate([d1, [0]])
            profiles.append(d1_padded)
    
    n_valid = len(hf_residual_profiles)
    print(f"有效击球数: {n_valid}")
    
    rel_range = np.arange(-pre, post)
    
    # ========== 图1: 高频残差叠加 ==========
    fig, axes = plt.subplots(2, 2, figsize=(16, 10))
    
    for profiles, ax, title, color in [
        (hf_residual_profiles, axes[0, 0], '|a| 高频残差', 'steelblue'),
        (hf_ax_profiles, axes[0, 1], 'ax 高频残差', 'coral'),
        (hf_ay_profiles, axes[1, 0], 'ay 高频残差', 'seagreen'),
        (hf_az_profiles, axes[1, 1], 'az 高频残差', 'mediumpurple'),
    ]:
        for p in profiles:
            ax.plot(rel_range, p, alpha=0.15, color=color)
        
        mean_p = np.mean(profiles, axis=0)
        std_p = np.std(profiles, axis=0)
        rms_p = np.sqrt(np.mean(np.array(profiles)**2, axis=0))
        
        ax.plot(rel_range, mean_p, 'red', linewidth=2, label='均值')
        ax.plot(rel_range, rms_p, 'darkred', linewidth=1.5, linestyle='--', label='RMS')
        ax.axvline(0, color='black', linestyle='--', alpha=0.7, label='击球点')
        ax.axhline(0, color='gray', linestyle='-', alpha=0.3)
        ax.set_title(title)
        ax.set_ylabel('残差 (g)')
        ax.legend(fontsize=8)
        ax.grid(True, alpha=0.3)
    
    axes[-1, 0].set_xlabel('相对帧数 (0=角速度峰值)')
    axes[-1, 1].set_xlabel('相对帧数')
    
    plt.suptitle(f'高频残差叠加 (原始 - 5点中位数滤波, n={n_valid})', fontsize=13, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "shock_v2_hf_residual.png"), dpi=150, bbox_inches='tight')
    print("图1: shock_v2_hf_residual.png")
    plt.close()
    
    # ========== 图2: 帧间差分 ==========
    fig, axes = plt.subplots(2, 2, figsize=(16, 10))
    
    for profiles, ax, title, color in [
        (diff1_profiles, axes[0, 0], '|a| 帧间差分', 'steelblue'),
        (diff1_ax_profiles, axes[0, 1], 'ax 帧间差分', 'coral'),
        (diff1_ay_profiles, axes[1, 0], 'ay 帧间差分', 'seagreen'),
        (diff1_az_profiles, axes[1, 1], 'az 帧间差分', 'mediumpurple'),
    ]:
        for p in profiles:
            ax.plot(rel_range, p, alpha=0.15, color=color)
        
        mean_p = np.mean(profiles, axis=0)
        ax.plot(rel_range, mean_p, 'red', linewidth=2.5, label='均值')
        ax.axvline(0, color='black', linestyle='--', alpha=0.7, label='击球点')
        
        # 标注击球帧均值 vs 远离击球的均值
        hit_zone_mean = np.mean([p[pre-2:pre+3] for p in profiles])
        away_mean = np.mean([np.concatenate([p[:pre-15], p[pre+15:]]) for p in profiles])
        ax.text(0.02, 0.98, f'击球区: {hit_zone_mean:.2f}g\n远离区: {away_mean:.2f}g\n比值: {hit_zone_mean/away_mean:.1f}x',
               transform=ax.transAxes, fontsize=9, verticalalignment='top',
               bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))
        
        ax.set_title(title)
        ax.set_ylabel('|diff| (g)')
        ax.legend(fontsize=8)
        ax.grid(True, alpha=0.3)
    
    axes[-1, 0].set_xlabel('相对帧数')
    axes[-1, 1].set_xlabel('相对帧数')
    
    plt.suptitle(f'帧间差分 |a[i]-a[i-1]| (n={n_valid})', fontsize=13, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "shock_v2_frame_diff.png"), dpi=150, bbox_inches='tight')
    print("图2: shock_v2_frame_diff.png")
    plt.close()
    
    # ========== 图3: 量程饱和分析 ==========
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    
    ax = axes[0]
    # 选几个典型击球，绘制原始值查看是否平顶截断
    for i in range(min(12, n_valid)):
        session_id, df, hit = all_hits_data[i]
        start = max(0, hit['idx'] - 20)
        end = min(len(df), hit['idx'] + 15)
        w = df.iloc[start:end]
        rel = range(start - hit['idx'], end - hit['idx'])
        raw_mag = np.sqrt(w['AX'].values**2 + w['AY'].values**2 + w['AZ'].values**2)
        ax.plot(rel, raw_mag * ACCEL_SENSITIVITY, alpha=0.5)
    
    ax.axhline(16, color='red', linestyle='--', linewidth=2, label='16g量程上限')
    ax.axvline(0, color='black', linestyle='--', alpha=0.5)
    ax.set_xlabel('相对帧数')
    ax.set_ylabel('|a| (g)')
    ax.set_title('击球时加速度波形 (检查平顶截断)')
    ax.legend()
    ax.grid(True, alpha=0.3)
    
    ax = axes[1]
    ax.hist(np.array(max_raw_at_hit) * ACCEL_SENSITIVITY, bins=30,
           color='coral', edgecolor='black', alpha=0.7)
    ax.axvline(16, color='red', linestyle='--', linewidth=2, label='16g量程上限')
    ax.set_xlabel('击球帧附近最大 |a| (g)')
    ax.set_ylabel('次数')
    ax.set_title(f'击球帧加速度峰值分布 (饱和比={saturated_at_hit}/{n_valid})')
    ax.legend()
    
    plt.suptitle('加速度计量程饱和分析', fontsize=13, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "shock_v2_saturation.png"), dpi=150, bbox_inches='tight')
    print("图3: shock_v2_saturation.png")
    plt.close()
    
    # ========== 图4: 关键对比 — 击球帧 vs 挥拍中段 vs 静态 ==========
    fig, axes = plt.subplots(2, 3, figsize=(18, 10))
    
    # 收集三个区域的统计
    zones = {
        'hit_2': {'label': '击球帧+-1', 'hf': [], 'diff': [], 'color': 'red'},
        'swing_mid': {'label': '挥拍中段(-20:-10)', 'hf': [], 'diff': [], 'color': 'orange'},
        'pre_swing': {'label': '静态(-45:-35)', 'hf': [], 'diff': [], 'color': 'steelblue'},
    }
    
    for i in range(n_valid):
        hf = np.abs(hf_residual_profiles[i])
        d1 = diff1_profiles[i]
        
        # 击球帧 ±1
        zones['hit_2']['hf'].extend(hf[pre-1:pre+2])
        zones['hit_2']['diff'].extend(d1[pre-1:pre+2])
        # 挥拍中段 (击球前20-10帧)
        zones['swing_mid']['hf'].extend(hf[pre-20:pre-10])
        zones['swing_mid']['diff'].extend(d1[pre-20:pre-10])
        # 静态（击球前45-35帧）
        zones['pre_swing']['hf'].extend(hf[pre-45:pre-35])
        zones['pre_swing']['diff'].extend(d1[pre-45:pre-35])
    
    # |a| 的高频残差分布对比
    ax = axes[0, 0]
    for z in zones.values():
        ax.hist(z['hf'], bins=50, alpha=0.5, color=z['color'], density=True, label=z['label'])
    ax.set_xlabel('|高频残差| (g)')
    ax.set_title('|a| 高频残差分布')
    ax.legend(fontsize=8)
    
    # |a| 的帧间差分分布对比
    ax = axes[0, 1]
    for z in zones.values():
        ax.hist(z['diff'], bins=50, alpha=0.5, color=z['color'], density=True, label=z['label'])
    ax.set_xlabel('帧间差分 (g)')
    ax.set_title('|a| 帧间差分分布')
    ax.legend(fontsize=8)
    
    # 均值对比条形图
    ax = axes[0, 2]
    zone_names = list(zones.keys())
    hf_means = [np.mean(zones[z]['hf']) for z in zone_names]
    diff_means = [np.mean(zones[z]['diff']) for z in zone_names]
    x = np.arange(3)
    b1 = ax.bar(x - 0.15, hf_means, 0.3, label='高频残差均值',
               color=[zones[z]['color'] for z in zone_names], alpha=0.7, edgecolor='black')
    b2 = ax.bar(x + 0.15, diff_means, 0.3, label='帧间差分均值',
               color=[zones[z]['color'] for z in zone_names], alpha=0.4, edgecolor='black', hatch='//')
    ax.set_xticks(x)
    ax.set_xticklabels([zones[z]['label'] for z in zone_names], fontsize=8)
    ax.set_ylabel('均值 (g)')
    ax.set_title('三个区域对比')
    ax.legend(fontsize=8)
    
    # 下排：各轴分别对比
    for ci, (hf_profiles, ax_label) in enumerate([
        (hf_ax_profiles, 'ax (拍长轴)'),
        (hf_ay_profiles, 'ay'),
        (hf_az_profiles, 'az'),
    ]):
        ax = axes[1, ci]
        
        hit_hf = []
        swing_hf = []
        static_hf = []
        
        for hf in hf_profiles:
            abs_hf = np.abs(hf)
            hit_hf.extend(abs_hf[pre-1:pre+2])
            swing_hf.extend(abs_hf[pre-20:pre-10])
            static_hf.extend(abs_hf[pre-45:pre-35])
        
        labels = ['击球+-1帧', '挥拍中段', '静态']
        means = [np.mean(hit_hf), np.mean(swing_hf), np.mean(static_hf)]
        colors = ['red', 'orange', 'steelblue']
        bars = ax.bar(range(3), means, color=colors, alpha=0.7, edgecolor='black')
        
        # 在柱子上标注数值和比值
        for bi, (m, bar) in enumerate(zip(means, bars)):
            ax.text(bar.get_x() + bar.get_width()/2, bar.get_height() + 0.01,
                   f'{m:.3f}g', ha='center', fontsize=9)
        
        if means[1] > 0:
            ax.text(0, max(means)*1.15, f'击球/挥拍={means[0]/means[1]:.2f}x', 
                   fontsize=10, color='red', fontweight='bold')
        
        ax.set_xticks(range(3))
        ax.set_xticklabels(labels, fontsize=9)
        ax.set_ylabel('|高频残差| 均值 (g)')
        ax.set_title(f'{ax_label}')
    
    plt.suptitle('击球帧 vs 挥拍中段 vs 静态：高频残差对比', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "shock_v2_zone_comparison.png"), dpi=150, bbox_inches='tight')
    print("图4: shock_v2_zone_comparison.png")
    plt.close()
    
    # ========== 图5: 加速度计原始数据的特写（找冲击脉冲的直接证据）==========
    fig, axes = plt.subplots(4, 3, figsize=(18, 16))
    
    # 选 12 个击球，直接看加速度的原始曲线特写
    indices = np.linspace(0, len(all_hits_data)-1, 12, dtype=int)
    
    for i, idx in enumerate(indices):
        session_id, df, hit = all_hits_data[idx]
        row, col = i // 3, i % 3
        ax = axes[row, col]
        
        # 只看击球前后各10帧（~160ms窗口 = 很近的特写）
        cp = 10
        start = max(0, hit['idx'] - cp)
        end = min(len(df), hit['idx'] + cp)
        w = df.iloc[start:end]
        rel = range(start - hit['idx'], end - hit['idx'])
        
        ax.plot(rel, w['ax_g'], 'o-', markersize=4, label='ax', alpha=0.8)
        ax.plot(rel, w['ay_g'], 's-', markersize=4, label='ay', alpha=0.8)
        ax.plot(rel, w['az_g'], '^-', markersize=4, label='az', alpha=0.8)
        ax.plot(rel, w['accel_mag'], 'D-', markersize=4, color='red', label='|a|', linewidth=2)
        
        ax.axvline(0, color='black', linestyle='--', alpha=0.5)
        ax.set_title(f'{hit["speed_kmh"]:.0f}km/h @ {session_id[-6:]}', fontsize=9)
        ax.grid(True, alpha=0.3)
        if i == 0:
            ax.legend(fontsize=7)
    
    for ax in axes[-1]:
        ax.set_xlabel('帧 (16ms/帧)')
    for ax in axes[:, 0]:
        ax.set_ylabel('加速度 (g)')
    
    plt.suptitle('击球时刻特写 (每格=16ms): 寻找冲击脉冲的直接证据', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "shock_v2_closeup.png"), dpi=150, bbox_inches='tight')
    print("图5: shock_v2_closeup.png")
    plt.close()
    
    # ========== 打印定量结论 ==========
    print("\n" + "="*70)
    print("击球冲击信号 — 定量分析结论")
    print("="*70)
    
    print(f"\n总有效击球数: {n_valid}")
    
    # 高频残差统计
    print(f"\n--- 1. 高频残差分析 (原始 - 5点中位数平滑) ---")
    for name, profiles in [
        ('|a|', hf_residual_profiles),
        ('ax (拍长轴)', hf_ax_profiles),
        ('ay', hf_ay_profiles),
        ('az', hf_az_profiles),
    ]:
        hit_vals = [np.mean(np.abs(p[pre-1:pre+2])) for p in profiles]
        swing_vals = [np.mean(np.abs(p[pre-20:pre-10])) for p in profiles]
        static_vals = [np.mean(np.abs(p[pre-45:pre-35])) for p in profiles]
        
        hm = np.mean(hit_vals)
        sm = np.mean(swing_vals)
        stm = np.mean(static_vals)
        
        print(f"  {name}: 击球={hm:.4f}g, 挥拍中段={sm:.4f}g, 静态={stm:.4f}g "
              f"| 击球/挥拍={hm/sm:.2f}x | 击球/静态={hm/stm:.2f}x")
    
    # 帧间差分统计
    print(f"\n--- 2. 帧间差分分析 ---")
    for name, profiles in [
        ('|a|', diff1_profiles),
        ('ax', diff1_ax_profiles),
        ('ay', diff1_ay_profiles),
        ('az', diff1_az_profiles),
    ]:
        hit_vals = [np.mean(p[pre-1:pre+2]) for p in profiles]
        swing_vals = [np.mean(p[pre-20:pre-10]) for p in profiles]
        
        hm = np.mean(hit_vals)
        sm = np.mean(swing_vals)
        
        print(f"  {name}: 击球={hm:.3f}g/帧, 挥拍中段={sm:.3f}g/帧 | 比值={hm/sm:.2f}x")
    
    # 饱和分析
    print(f"\n--- 3. 量程饱和分析 ---")
    print(f"  击球时加速度峰值 > 量程上限的比例: {saturated_at_hit}/{n_valid} ({saturated_at_hit/n_valid*100:.0f}%)")
    max_g = np.max(np.array(max_raw_at_hit) * ACCEL_SENSITIVITY)
    mean_g = np.mean(np.array(max_raw_at_hit) * ACCEL_SENSITIVITY)
    print(f"  击球时最大原始加速度: {max_g:.1f}g (均值={mean_g:.1f}g)")
    print(f"  加速度计量程: +-16g")
    if saturated_at_hit > n_valid * 0.3:
        print(f"  ⚠️ 大量击球发生量程饱和! 真实冲击峰值被截断!")
        print(f"     → 冲击可能实际远超16g，但被硬件限制截断了")
    
    # 综合结论
    print(f"\n{'='*70}")
    print("综合结论")
    print("="*70)
    
    hf_hit = np.mean([np.mean(np.abs(p[pre-1:pre+2])) for p in hf_residual_profiles])
    hf_swing = np.mean([np.mean(np.abs(p[pre-20:pre-10])) for p in hf_residual_profiles])
    
    diff_hit = np.mean([np.mean(p[pre-1:pre+2]) for p in diff1_profiles])
    diff_swing = np.mean([np.mean(p[pre-20:pre-10]) for p in diff1_profiles])
    
    hf_ratio = hf_hit / hf_swing if hf_swing > 0 else 0
    diff_ratio = diff_hit / diff_swing if diff_swing > 0 else 0
    
    print(f"\n  高频残差 击球/挥拍中段 比值: {hf_ratio:.2f}x")
    print(f"  帧间差分 击球/挥拍中段 比值: {diff_ratio:.2f}x")
    
    print(f"\n  关键物理事实:")
    print(f"    1. 采样率 62.5Hz (16ms/帧)")
    print(f"    2. 网球冲击持续时间 ~4-5ms")
    print(f"    3. 16ms采样窗口内冲击仅占 ~30%")
    print(f"    4. 冲击可能落在两个采样点之间而完全被错过")
    print(f"    5. 避震器在弦的底部，距击球甜点 30-40cm")
    print(f"       冲击经弦传导后可能被展宽和衰减")
    
    if saturated_at_hit / n_valid > 0.1:
        print(f"\n  ⚠️ 重要发现: {saturated_at_hit/n_valid*100:.0f}% 的击球发生了加速度计饱和")
        print(f"     这意味着:")
        print(f"     - 加速度确实在击球时有极端值（超过16g）")
        print(f"     - 但无法区分这是向心力饱和还是冲击导致的饱和")
        print(f"     - 需要更大量程 (>=32g) 的加速度计才能看到完整波形")
    
    if hf_ratio > 1.5 or diff_ratio > 1.5:
        print(f"\n  ✅ 数据表明: 击球时刻的高频分量比挥拍中段更强")
        print(f"     虽然大部分加速度来自向心力，但冲击确实贡献了可检测的额外分量")
        print(f"     → 如果提升采样率到 480Hz+，冲击特征会更明显")
    else:
        print(f"\n  ❌ 数据表明: 在当前采样率下，击球冲击没有额外的高频特征")
        print(f"     所有加速度变化都可以被挥拍的平滑加减速解释")
        print(f"     → 需要提升采样率才能捕获冲击脉冲")


if __name__ == "__main__":
    analyze_impact_shock()
