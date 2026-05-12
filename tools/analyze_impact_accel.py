"""
击球时点加速度计数据特征分析
===========================
分析所有训练数据，找到击球瞬间，检查加速度计是否有显著特征。
"""

import os
import glob
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from scipy.signal import find_peaks
from pathlib import Path

plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei']
plt.rcParams['axes.unicode_minus'] = False

# 传感器参数
GYRO_SENSITIVITY = 0.140    # dps/LSB
ACCEL_SENSITIVITY = 0.000488  # g/LSB
DEG_TO_RAD = np.pi / 180

DATA_DIR = Path(__file__).parent.parent / "test data"


def load_rawdata(filepath):
    """加载原始数据并转换为物理单位"""
    df = pd.read_csv(filepath)
    # 去除重复时间戳行
    df = df.drop_duplicates(subset=['Time_ms'], keep='last').reset_index(drop=True)
    
    # 转换为物理单位
    df['gx_dps'] = df['GX'] * GYRO_SENSITIVITY
    df['gy_dps'] = df['GY'] * GYRO_SENSITIVITY
    df['gz_dps'] = df['GZ'] * GYRO_SENSITIVITY
    df['gx_rad'] = df['gx_dps'] * DEG_TO_RAD
    df['gy_rad'] = df['gy_dps'] * DEG_TO_RAD
    df['gz_rad'] = df['gz_dps'] * DEG_TO_RAD
    
    df['ax_g'] = df['AX'] * ACCEL_SENSITIVITY
    df['ay_g'] = df['AY'] * ACCEL_SENSITIVITY
    df['az_g'] = df['AZ'] * ACCEL_SENSITIVITY
    
    # 合成量
    df['omega_yz'] = np.sqrt(df['gy_rad']**2 + df['gz_rad']**2)
    df['omega_total'] = np.sqrt(df['gx_rad']**2 + df['gy_rad']**2 + df['gz_rad']**2)
    df['accel_mag'] = np.sqrt(df['ax_g']**2 + df['ay_g']**2 + df['az_g']**2)
    
    return df


def detect_hits_from_raw(df, min_omega_yz=5.0, min_speed_kmh=40, radius=0.30):
    """从原始数据中检测击球时点（复刻算法逻辑）"""
    omega_yz = df['omega_yz'].values
    times = df['Time_ms'].values
    
    # 找 omega_yz 峰值
    peaks, properties = find_peaks(omega_yz, 
                                    height=min_omega_yz,
                                    distance=int(3000 / 16),  # ~3s cooldown
                                    prominence=3.0)
    
    # 速度过滤
    hits = []
    for p in peaks:
        speed_ms = radius * omega_yz[p]
        speed_kmh = speed_ms * 3.6
        if speed_kmh >= min_speed_kmh:
            hits.append({
                'idx': p,
                'time_ms': times[p],
                'omega_yz': omega_yz[p],
                'speed_kmh': speed_kmh
            })
    return hits


def extract_window(df, hit_idx, pre_frames=60, post_frames=60):
    """提取击球前后窗口数据"""
    start = max(0, hit_idx - pre_frames)
    end = min(len(df), hit_idx + post_frames)
    window = df.iloc[start:end].copy()
    window['relative_idx'] = range(start - hit_idx, end - hit_idx)
    return window


def compute_accel_features(df, hit_idx, pre_frames=10, post_frames=10):
    """计算击球时点附近加速度计的统计特征"""
    start = max(0, hit_idx - pre_frames)
    end = min(len(df), hit_idx + post_frames)
    window = df.iloc[start:end]
    
    # 击球前静态窗口（20帧≈320ms，用于对比）
    static_start = max(0, hit_idx - 60)
    static_end = max(0, hit_idx - 40)
    static = df.iloc[static_start:static_end] if static_end > static_start else window
    
    features = {}
    # 击球窗口
    features['hit_accel_mag_max'] = window['accel_mag'].max()
    features['hit_accel_mag_mean'] = window['accel_mag'].mean()
    features['hit_accel_mag_std'] = window['accel_mag'].std()
    features['hit_ax_max'] = window['ax_g'].abs().max()
    features['hit_ay_max'] = window['ay_g'].abs().max()
    features['hit_az_max'] = window['az_g'].abs().max()
    features['hit_ax_range'] = window['ax_g'].max() - window['ax_g'].min()
    features['hit_ay_range'] = window['ay_g'].max() - window['ay_g'].min()
    features['hit_az_range'] = window['az_g'].max() - window['az_g'].min()
    
    # 击球前静态窗口
    features['static_accel_mag_mean'] = static['accel_mag'].mean()
    features['static_accel_mag_std'] = static['accel_mag'].std()
    
    # 击球/静态的加速度幅值比
    if features['static_accel_mag_mean'] > 0:
        features['accel_ratio'] = features['hit_accel_mag_max'] / features['static_accel_mag_mean']
    else:
        features['accel_ratio'] = 0
    
    # 加速度突变（一阶差分最大值）
    if len(window) > 1:
        accel_diff = window['accel_mag'].diff().abs()
        features['accel_max_jerk'] = accel_diff.max()
    else:
        features['accel_max_jerk'] = 0
    
    return features


def analyze_all_sessions():
    """分析所有训练session"""
    rawdata_files = sorted(glob.glob(str(DATA_DIR / "rawdata_*.csv")))
    
    all_hits = []
    all_features = []
    session_summaries = []
    
    for raw_file in rawdata_files:
        session_id = Path(raw_file).stem.replace("rawdata_", "")
        print(f"\n{'='*60}")
        print(f"Session: {session_id}")
        
        df = load_rawdata(raw_file)
        print(f"  数据帧数: {len(df)}, 时长: {df['Time_ms'].iloc[-1]/1000:.1f}s")
        
        hits = detect_hits_from_raw(df)
        print(f"  检测到 {len(hits)} 次击球")
        
        for h in hits:
            h['session'] = session_id
            features = compute_accel_features(df, h['idx'])
            features['session'] = session_id
            features['speed_kmh'] = h['speed_kmh']
            features['omega_yz'] = h['omega_yz']
            all_features.append(features)
            all_hits.append((session_id, df, h))
            
            print(f"    击球 @ {h['time_ms']}ms: speed={h['speed_kmh']:.1f}km/h, "
                  f"accel_mag_max={features['hit_accel_mag_max']:.2f}g, "
                  f"ratio={features['accel_ratio']:.2f}x, "
                  f"jerk={features['accel_max_jerk']:.2f}g")
        
        session_summaries.append({
            'session': session_id,
            'n_frames': len(df),
            'duration_s': df['Time_ms'].iloc[-1] / 1000,
            'n_hits': len(hits)
        })
    
    return all_hits, pd.DataFrame(all_features), session_summaries


def plot_hit_waveforms(all_hits, max_plots=12):
    """绘制典型击球的波形（角速度 + 加速度对比）"""
    n = min(len(all_hits), max_plots)
    if n == 0:
        print("没有检测到击球")
        return
    
    # 均匀选取
    indices = np.linspace(0, len(all_hits)-1, n, dtype=int)
    
    fig, axes = plt.subplots(n, 2, figsize=(18, 4*n))
    if n == 1:
        axes = axes.reshape(1, -1)
    
    for i, idx in enumerate(indices):
        session_id, df, hit = all_hits[idx]
        window = extract_window(df, hit['idx'], pre_frames=80, post_frames=60)
        rel = window['relative_idx']
        
        # 左图：角速度
        ax1 = axes[i, 0]
        ax1.plot(rel, window['gy_rad'], label='ωy', alpha=0.8)
        ax1.plot(rel, window['gz_rad'], label='ωz', alpha=0.8)
        ax1.plot(rel, window['omega_yz'], label='|ωyz|', color='red', linewidth=2)
        ax1.axvline(0, color='black', linestyle='--', alpha=0.5, label='击球点')
        ax1.set_ylabel('角速度 (rad/s)')
        ax1.set_title(f'{session_id} - Hit @ {hit["time_ms"]}ms ({hit["speed_kmh"]:.0f}km/h)')
        ax1.legend(fontsize=8)
        ax1.grid(True, alpha=0.3)
        
        # 右图：加速度
        ax2 = axes[i, 1]
        ax2.plot(rel, window['ax_g'], label='ax', alpha=0.8)
        ax2.plot(rel, window['ay_g'], label='ay', alpha=0.8)
        ax2.plot(rel, window['az_g'], label='az', alpha=0.8)
        ax2.plot(rel, window['accel_mag'], label='|a|', color='red', linewidth=2)
        ax2.axvline(0, color='black', linestyle='--', alpha=0.5, label='击球点')
        ax2.set_ylabel('加速度 (g)')
        ax2.set_title(f'加速度计 - Hit @ {hit["time_ms"]}ms')
        ax2.legend(fontsize=8)
        ax2.grid(True, alpha=0.3)
    
    axes[-1, 0].set_xlabel('相对帧数 (0=击球时刻, ~16ms/帧)')
    axes[-1, 1].set_xlabel('相对帧数 (0=击球时刻, ~16ms/帧)')
    
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "impact_waveforms.png"), dpi=150, bbox_inches='tight')
    print(f"\n波形图已保存: {DATA_DIR / 'impact_waveforms.png'}")
    plt.close()


def plot_accel_feature_analysis(feat_df):
    """绘制加速度特征统计分析"""
    fig, axes = plt.subplots(2, 3, figsize=(18, 10))
    
    # 1. 击球时点加速度幅值分布
    ax = axes[0, 0]
    ax.hist(feat_df['hit_accel_mag_max'], bins=20, color='steelblue', edgecolor='black', alpha=0.7)
    ax.axvline(feat_df['hit_accel_mag_max'].mean(), color='red', linestyle='--', 
              label=f'均值={feat_df["hit_accel_mag_max"].mean():.2f}g')
    ax.set_xlabel('击球时点加速度幅值峰值 (g)')
    ax.set_ylabel('次数')
    ax.set_title('击球时点 |a| 峰值分布')
    ax.legend()
    
    # 2. 加速度ratio分布（击球/静态）
    ax = axes[0, 1]
    ax.hist(feat_df['accel_ratio'], bins=20, color='coral', edgecolor='black', alpha=0.7)
    ax.axvline(feat_df['accel_ratio'].mean(), color='red', linestyle='--',
              label=f'均值={feat_df["accel_ratio"].mean():.2f}x')
    ax.set_xlabel('加速度幅值比 (击球峰值/静态均值)')
    ax.set_ylabel('次数')
    ax.set_title('击球时点加速度突变比')
    ax.legend()
    
    # 3. 速度 vs 加速度幅值（是否有相关性）
    ax = axes[0, 2]
    sc = ax.scatter(feat_df['speed_kmh'], feat_df['hit_accel_mag_max'], 
                    c=feat_df['accel_ratio'], cmap='hot', s=60, edgecolor='black', alpha=0.7)
    plt.colorbar(sc, ax=ax, label='加速度比')
    ax.set_xlabel('计算球速 (km/h)')
    ax.set_ylabel('击球时点 |a| 峰值 (g)')
    ax.set_title('速度 vs 加速度峰值')
    # 拟合线
    if len(feat_df) > 2:
        z = np.polyfit(feat_df['speed_kmh'], feat_df['hit_accel_mag_max'], 1)
        corr = feat_df['speed_kmh'].corr(feat_df['hit_accel_mag_max'])
        x_line = np.linspace(feat_df['speed_kmh'].min(), feat_df['speed_kmh'].max(), 50)
        ax.plot(x_line, np.polyval(z, x_line), 'b--', alpha=0.5, label=f'r={corr:.3f}')
        ax.legend()
    
    # 4. 各轴加速度范围对比
    ax = axes[1, 0]
    data = [feat_df['hit_ax_range'], feat_df['hit_ay_range'], feat_df['hit_az_range']]
    bp = ax.boxplot(data, labels=['ax range', 'ay range', 'az range'], patch_artist=True)
    colors = ['#FF9999', '#99CC99', '#9999FF']
    for patch, color in zip(bp['boxes'], colors):
        patch.set_facecolor(color)
    ax.set_ylabel('加速度动态范围 (g)')
    ax.set_title('各轴加速度在击球窗口的动态范围')
    
    # 5. 加速度突变（jerk）分布
    ax = axes[1, 1]
    ax.hist(feat_df['accel_max_jerk'], bins=20, color='mediumpurple', edgecolor='black', alpha=0.7)
    ax.axvline(feat_df['accel_max_jerk'].mean(), color='red', linestyle='--',
              label=f'均值={feat_df["accel_max_jerk"].mean():.2f}g/帧')
    ax.set_xlabel('最大加速度突变 (g/帧)')
    ax.set_ylabel('次数')
    ax.set_title('击球时点加速度变化率')
    ax.legend()
    
    # 6. 静态 vs 动态加速度对比
    ax = axes[1, 2]
    ax.scatter(feat_df['static_accel_mag_mean'], feat_df['hit_accel_mag_max'],
              s=60, c='steelblue', edgecolor='black', alpha=0.7)
    ax.plot([0, feat_df['hit_accel_mag_max'].max()], 
           [0, feat_df['hit_accel_mag_max'].max()], 'r--', alpha=0.5, label='1:1线')
    ax.set_xlabel('静态加速度均值 (g)')
    ax.set_ylabel('击球时点加速度峰值 (g)')
    ax.set_title('静态 vs 击球时加速度')
    ax.legend()
    
    plt.suptitle('击球时点加速度计特征分析', fontsize=14, fontweight='bold', y=1.02)
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "impact_accel_features.png"), dpi=150, bbox_inches='tight')
    print(f"特征分析图已保存: {DATA_DIR / 'impact_accel_features.png'}")
    plt.close()


def plot_overlay_comparison(all_hits):
    """叠加对比所有击球的加速度波形（对齐到击球时刻）"""
    if not all_hits:
        return
    
    fig, axes = plt.subplots(2, 2, figsize=(16, 12))
    
    pre, post = 50, 40
    
    for session_id, df, hit in all_hits:
        window = extract_window(df, hit['idx'], pre_frames=pre, post_frames=post)
        rel = window['relative_idx'].values
        alpha = 0.3
        
        axes[0, 0].plot(rel, window['accel_mag'], alpha=alpha, color='steelblue')
        axes[0, 1].plot(rel, window['ax_g'], alpha=alpha, color='coral')
        axes[1, 0].plot(rel, window['ay_g'], alpha=alpha, color='seagreen')
        axes[1, 1].plot(rel, window['az_g'], alpha=alpha, color='mediumpurple')
    
    # 叠加平均波形
    max_len = pre + post
    accel_mag_stack = []
    ax_stack, ay_stack, az_stack = [], [], []
    
    for session_id, df, hit in all_hits:
        window = extract_window(df, hit['idx'], pre_frames=pre, post_frames=post)
        if len(window) == max_len:
            accel_mag_stack.append(window['accel_mag'].values)
            ax_stack.append(window['ax_g'].values)
            ay_stack.append(window['ay_g'].values)
            az_stack.append(window['az_g'].values)
    
    if accel_mag_stack:
        rel_range = np.arange(-pre, post)
        mean_mag = np.mean(accel_mag_stack, axis=0)
        mean_ax = np.mean(ax_stack, axis=0)
        mean_ay = np.mean(ay_stack, axis=0)
        mean_az = np.mean(az_stack, axis=0)
        
        axes[0, 0].plot(rel_range, mean_mag, color='red', linewidth=2.5, label='平均')
        axes[0, 1].plot(rel_range, mean_ax, color='red', linewidth=2.5, label='平均')
        axes[1, 0].plot(rel_range, mean_ay, color='red', linewidth=2.5, label='平均')
        axes[1, 1].plot(rel_range, mean_az, color='red', linewidth=2.5, label='平均')
    
    titles = ['加速度幅值 |a| (g)', 'X轴加速度 ax (g)', 'Y轴加速度 ay (g)', 'Z轴加速度 az (g)']
    for i, (ax, title) in enumerate(zip(axes.flat, titles)):
        ax.axvline(0, color='black', linestyle='--', alpha=0.7, label='击球点')
        ax.set_title(title)
        ax.set_xlabel('相对帧数 (0=击球时刻)')
        ax.set_ylabel('加速度 (g)')
        ax.legend(fontsize=9)
        ax.grid(True, alpha=0.3)
    
    plt.suptitle(f'所有击球加速度波形叠加 (n={len(all_hits)})', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "impact_accel_overlay.png"), dpi=150, bbox_inches='tight')
    print(f"叠加对比图已保存: {DATA_DIR / 'impact_accel_overlay.png'}")
    plt.close()


def plot_accel_vs_gyro_timing(all_hits):
    """分析加速度峰值与角速度峰值的时间关系"""
    if not all_hits:
        return
    
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    
    pre, post = 40, 40
    accel_peak_offsets = []
    accel_jerk_offsets = []
    
    for session_id, df, hit in all_hits:
        window = extract_window(df, hit['idx'], pre_frames=pre, post_frames=post)
        rel = window['relative_idx'].values
        
        # 加速度幅值峰值位置
        accel_peak_idx = window['accel_mag'].values.argmax()
        accel_peak_offset = rel[accel_peak_idx]
        accel_peak_offsets.append(accel_peak_offset)
        
        # 加速度最大变化率位置
        if len(window) > 1:
            jerk = np.abs(np.diff(window['accel_mag'].values))
            jerk_peak_idx = jerk.argmax()
            accel_jerk_offsets.append(rel[jerk_peak_idx])
    
    ax = axes[0]
    ax.hist(accel_peak_offsets, bins=range(-pre, post+1), color='steelblue', 
           edgecolor='black', alpha=0.7)
    ax.axvline(0, color='red', linestyle='--', linewidth=2, label='角速度峰值(击球点)')
    mean_offset = np.mean(accel_peak_offsets)
    ax.axvline(mean_offset, color='orange', linestyle='--', linewidth=2, 
              label=f'加速度峰值均值({mean_offset:.1f}帧)')
    ax.set_xlabel('相对角速度峰值的帧偏移')
    ax.set_ylabel('次数')
    ax.set_title('加速度幅值峰值 相对于 角速度峰值 的时间偏移')
    ax.legend()
    
    ax = axes[1]
    ax.hist(accel_jerk_offsets, bins=range(-pre, post+1), color='coral', 
           edgecolor='black', alpha=0.7)
    ax.axvline(0, color='red', linestyle='--', linewidth=2, label='角速度峰值(击球点)')
    mean_jerk_offset = np.mean(accel_jerk_offsets)
    ax.axvline(mean_jerk_offset, color='orange', linestyle='--', linewidth=2,
              label=f'jerk峰值均值({mean_jerk_offset:.1f}帧)')
    ax.set_xlabel('相对角速度峰值的帧偏移')
    ax.set_ylabel('次数')
    ax.set_title('加速度变化率峰值 相对于 角速度峰值 的时间偏移')
    ax.legend()
    
    plt.suptitle('加速度与角速度的时间关系', fontsize=13, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "impact_timing_analysis.png"), dpi=150, bbox_inches='tight')
    print(f"时间关系图已保存: {DATA_DIR / 'impact_timing_analysis.png'}")
    plt.close()


def plot_frequency_analysis(all_hits):
    """对击球时点附近的加速度做频域分析，看是否有冲击特征"""
    if not all_hits:
        return
    
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    
    fs = 1000 / 16  # ~62.5Hz 采样率
    
    # 击球窗口 vs 非击球窗口的频谱对比
    hit_spectra = []
    idle_spectra = []
    
    for session_id, df, hit in all_hits:
        # 击球窗口：前后各20帧
        hit_window = extract_window(df, hit['idx'], pre_frames=20, post_frames=20)
        signal_hit = hit_window['accel_mag'].values
        
        # 静态窗口：击球前80-40帧
        idle_start = max(0, hit['idx'] - 80)
        idle_end = max(0, hit['idx'] - 40)
        if idle_end - idle_start >= 20:
            signal_idle = df.iloc[idle_start:idle_end]['accel_mag'].values
        else:
            continue
        
        # FFT
        n_hit = len(signal_hit)
        if n_hit > 4:
            fft_hit = np.abs(np.fft.rfft(signal_hit - np.mean(signal_hit)))
            freqs_hit = np.fft.rfftfreq(n_hit, d=1/fs)
            hit_spectra.append((freqs_hit, fft_hit))
        
        n_idle = len(signal_idle)
        if n_idle > 4:
            fft_idle = np.abs(np.fft.rfft(signal_idle - np.mean(signal_idle)))
            freqs_idle = np.fft.rfftfreq(n_idle, d=1/fs)
            idle_spectra.append((freqs_idle, fft_idle))
    
    # 绘制
    ax = axes[0]
    for freqs, spec in hit_spectra:
        ax.plot(freqs, spec, alpha=0.3, color='coral')
    ax.set_xlabel('频率 (Hz)')
    ax.set_ylabel('幅值')
    ax.set_title('击球窗口 加速度频谱')
    ax.grid(True, alpha=0.3)
    
    ax = axes[1]
    for freqs, spec in idle_spectra:
        ax.plot(freqs, spec, alpha=0.3, color='steelblue')
    ax.set_xlabel('频率 (Hz)')
    ax.set_ylabel('幅值')
    ax.set_title('静态窗口 加速度频谱')
    ax.grid(True, alpha=0.3)
    
    plt.suptitle(f'击球 vs 静态 加速度频谱对比 (采样率={fs:.1f}Hz)', fontsize=13, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "impact_freq_analysis.png"), dpi=150, bbox_inches='tight')
    print(f"频谱分析图已保存: {DATA_DIR / 'impact_freq_analysis.png'}")
    plt.close()


def print_summary(feat_df):
    """打印统计摘要"""
    print("\n" + "="*70)
    print("击球时点加速度计数据特征 —— 统计摘要")
    print("="*70)
    print(f"\n总击球数: {len(feat_df)}")
    print(f"来自 {feat_df['session'].nunique()} 个训练session")
    
    print(f"\n--- 击球时点加速度幅值 (g) ---")
    print(f"  峰值:  均值={feat_df['hit_accel_mag_max'].mean():.2f}, "
          f"std={feat_df['hit_accel_mag_max'].std():.2f}, "
          f"范围=[{feat_df['hit_accel_mag_max'].min():.2f}, {feat_df['hit_accel_mag_max'].max():.2f}]")
    print(f"  均值:  均值={feat_df['hit_accel_mag_mean'].mean():.2f}, "
          f"std={feat_df['hit_accel_mag_mean'].std():.2f}")
    
    print(f"\n--- 静态值（击球前~1s） ---")
    print(f"  加速度幅值均值: {feat_df['static_accel_mag_mean'].mean():.2f}g "
          f"(std={feat_df['static_accel_mag_std'].mean():.4f})")
    
    print(f"\n--- 击球/静态比 ---")
    print(f"  加速度幅值比: 均值={feat_df['accel_ratio'].mean():.2f}x, "
          f"范围=[{feat_df['accel_ratio'].min():.2f}, {feat_df['accel_ratio'].max():.2f}]")
    
    print(f"\n--- 加速度突变（jerk）---")
    print(f"  最大帧间变化: 均值={feat_df['accel_max_jerk'].mean():.2f}g/帧, "
          f"范围=[{feat_df['accel_max_jerk'].min():.2f}, {feat_df['accel_max_jerk'].max():.2f}]")
    
    print(f"\n--- 各轴动态范围 (g) ---")
    print(f"  ax: 均值={feat_df['hit_ax_range'].mean():.2f}, max={feat_df['hit_ax_range'].max():.2f}")
    print(f"  ay: 均值={feat_df['hit_ay_range'].mean():.2f}, max={feat_df['hit_ay_range'].max():.2f}")
    print(f"  az: 均值={feat_df['hit_az_range'].mean():.2f}, max={feat_df['hit_az_range'].max():.2f}")
    
    # 相关性分析
    corr_speed_accel = feat_df['speed_kmh'].corr(feat_df['hit_accel_mag_max'])
    corr_omega_accel = feat_df['omega_yz'].corr(feat_df['hit_accel_mag_max'])
    print(f"\n--- 相关性分析 ---")
    print(f"  球速 vs 加速度峰值: r={corr_speed_accel:.3f}")
    print(f"  角速度 vs 加速度峰值: r={corr_omega_accel:.3f}")
    
    # 量程分析
    accel_range = 16  # ±16g
    print(f"\n--- 量程利用率 ---")
    print(f"  加速度计量程: ±{accel_range}g")
    print(f"  击球时峰值占量程: {feat_df['hit_accel_mag_max'].max()/accel_range*100:.1f}%")
    print(f"  静态值占量程: {feat_df['static_accel_mag_mean'].mean()/accel_range*100:.1f}%")
    
    # 可分离性判断
    print(f"\n{'='*70}")
    print("关键结论")
    print("="*70)
    
    ratio_mean = feat_df['accel_ratio'].mean()
    jerk_mean = feat_df['accel_max_jerk'].mean()
    
    if ratio_mean > 5:
        print(f"✅ 加速度在击球时有非常显著的特征 (幅值比={ratio_mean:.1f}x)")
    elif ratio_mean > 2:
        print(f"⚠️ 加速度在击球时有一定特征，但不够显著 (幅值比={ratio_mean:.1f}x)")
    else:
        print(f"❌ 加速度在击球时特征不显著 (幅值比={ratio_mean:.1f}x)")
    
    if abs(corr_speed_accel) > 0.5:
        print(f"✅ 加速度与球速有较强相关性 (r={corr_speed_accel:.3f})，可能用于球速估算")
    elif abs(corr_speed_accel) > 0.3:
        print(f"⚠️ 加速度与球速有弱相关性 (r={corr_speed_accel:.3f})，球速估算可能需要更多特征")
    else:
        print(f"❌ 加速度与球速相关性很弱 (r={corr_speed_accel:.3f})，纯靠加速度估算球速不可行")
    
    print(f"\n传感器限制说明:")
    print(f"  - 当前采样率 ~62.5Hz，奈奎斯特频率仅 ~31Hz")
    print(f"  - 网球击球冲击通常包含数百Hz的高频分量")
    print(f"  - 如果冲击信号主要在高频，62.5Hz 采样可能会欠采样（aliasing）")
    print(f"  - ±16g 量程是否足够取决于安装位置的冲击传导")


def main():
    print("="*70)
    print("智能网球避震器 —— 击球时点加速度计特征分析")
    print("="*70)
    
    all_hits, feat_df, sessions = analyze_all_sessions()
    
    if feat_df.empty:
        print("\n⚠️ 没有检测到任何击球，无法分析")
        return
    
    print_summary(feat_df)
    
    print("\n\n正在生成可视化图表...")
    plot_hit_waveforms(all_hits)
    plot_accel_feature_analysis(feat_df)
    plot_overlay_comparison(all_hits)
    plot_accel_vs_gyro_timing(all_hits)
    plot_frequency_analysis(all_hits)
    
    # 保存特征数据
    feat_df.to_csv(str(DATA_DIR / "impact_accel_features.csv"), index=False)
    print(f"\n特征数据已保存: {DATA_DIR / 'impact_accel_features.csv'}")


if __name__ == "__main__":
    main()
