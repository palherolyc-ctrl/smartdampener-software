"""
击球冲击分析：分离挥拍向心力 vs 击球冲击
========================================
物理模型：
  - 向心加速度 a_c = ω²r，随角速度平滑变化
  - 切向加速度 a_t = αr = dω/dt × r
  - 击球冲击：极短脉冲（1-5ms），叠加在上述平滑分量之上

分析策略：
  1. 用 ω² 计算理论向心加速度，与实测加速度对比
  2. 提取残差 = 实测 - 理论，看击球时刻是否有突变
  3. 分析加速度二阶差分（jerk rate），看是否有冲击脉冲
  4. 对比"刚好击中球"和"挥空"（低速挥拍无击球）的波形差异
"""

import os
import glob
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from scipy.signal import find_peaks, savgol_filter
from pathlib import Path

plt.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei']
plt.rcParams['axes.unicode_minus'] = False

GYRO_SENSITIVITY = 0.140
ACCEL_SENSITIVITY = 0.000488
DEG_TO_RAD = np.pi / 180
SAMPLE_PERIOD_S = 0.016  # 16ms
RADIUS = 0.30  # 等效旋转半径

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


def compute_theoretical_centripetal(df, hit_idx, pre=50, post=40):
    """计算理论向心加速度 a_c = ω² × R，并与实测对比"""
    start = max(0, hit_idx - pre)
    end = min(len(df), hit_idx + post)
    w = df.iloc[start:end].copy()
    w['rel'] = range(start - hit_idx, end - hit_idx)
    
    # 理论向心加速度（大小）= ω_total² × R / g  (转换为g单位)
    w['a_centripetal_g'] = (w['omega_total']**2 * RADIUS) / 9.81
    
    # 理论切向加速度 = dω/dt × R / g
    domega = np.gradient(w['omega_total'].values, SAMPLE_PERIOD_S)
    w['a_tangential_g'] = np.abs(domega) * RADIUS / 9.81
    
    # 理论总加速度（重力 + 向心 + 切向的矢量和估算）
    # 简化：取幅值的 RSS
    w['a_theory_g'] = np.sqrt(1.0**2 + w['a_centripetal_g']**2 + w['a_tangential_g']**2)
    
    # 残差 = 实测 - 理论
    w['residual_g'] = w['accel_mag'] - w['a_theory_g']
    
    # 加速度的一阶差分 (jerk)
    w['jerk'] = np.abs(np.gradient(w['accel_mag'].values, SAMPLE_PERIOD_S))
    
    # 理论 jerk（从 ω 推导）
    w['jerk_theory'] = np.abs(np.gradient(w['a_theory_g'].values, SAMPLE_PERIOD_S))
    
    # jerk 残差
    w['jerk_residual'] = w['jerk'] - w['jerk_theory']
    
    return w


def find_swing_without_hit(df, hits, min_omega=3.0, max_omega=8.0):
    """找到有挥拍动作但未达到击球阈值的区段（可能是挥空或轻触）"""
    omega_yz = df['omega_yz'].values
    # 找小幅度的角速度峰值（未构成有效击球）
    peaks, props = find_peaks(omega_yz, height=min_omega, distance=int(2000/16))
    
    hit_times = set(h['idx'] for h in hits)
    swings = []
    for p in peaks:
        if p not in hit_times and omega_yz[p] < max_omega:
            # 确保离击球点足够远
            min_dist = min([abs(p - h['idx']) for h in hits]) if hits else 999
            if min_dist > 60:  # 至少1秒距离
                swings.append({'idx': p, 'omega_yz': omega_yz[p],
                               'speed_kmh': RADIUS * omega_yz[p] * 3.6})
    return swings


def plot_centripetal_decomposition(all_hits_data, max_plots=8):
    """绘制向心加速度分解图：理论 vs 实测 vs 残差"""
    n = min(len(all_hits_data), max_plots)
    indices = np.linspace(0, len(all_hits_data)-1, n, dtype=int)
    
    fig, axes = plt.subplots(n, 3, figsize=(20, 4*n))
    if n == 1:
        axes = axes.reshape(1, -1)
    
    for i, idx in enumerate(indices):
        session_id, df, hit = all_hits_data[idx]
        w = compute_theoretical_centripetal(df, hit['idx'])
        rel = w['rel']
        
        # 左：实测 vs 理论加速度
        ax = axes[i, 0]
        ax.plot(rel, w['accel_mag'], 'b-', linewidth=2, label='实测 |a|')
        ax.plot(rel, w['a_theory_g'], 'r--', linewidth=2, label='理论 (ω²R + αR + g)')
        ax.plot(rel, w['a_centripetal_g'], 'g:', linewidth=1.5, label='向心 ω²R/g')
        ax.axvline(0, color='black', linestyle='--', alpha=0.5)
        ax.set_ylabel('加速度 (g)')
        ax.set_title(f'{session_id} | {hit["speed_kmh"]:.0f}km/h')
        ax.legend(fontsize=7)
        ax.grid(True, alpha=0.3)
        
        # 中：残差 (实测-理论)
        ax = axes[i, 1]
        ax.plot(rel, w['residual_g'], 'purple', linewidth=1.5)
        ax.axvline(0, color='black', linestyle='--', alpha=0.5)
        ax.axhline(0, color='gray', linestyle='-', alpha=0.3)
        ax.fill_between(rel, w['residual_g'], 0, alpha=0.3, color='purple')
        ax.set_ylabel('残差 (g)')
        ax.set_title('残差 = 实测 − 理论')
        ax.grid(True, alpha=0.3)
        
        # 右：jerk对比
        ax = axes[i, 2]
        ax.plot(rel, w['jerk'], 'b-', linewidth=1.5, label='实测 jerk')
        ax.plot(rel, w['jerk_theory'], 'r--', linewidth=1.5, label='理论 jerk')
        ax.axvline(0, color='black', linestyle='--', alpha=0.5)
        ax.set_ylabel('Jerk (g/s)')
        ax.set_title('加速度变化率 (Jerk)')
        ax.legend(fontsize=8)
        ax.grid(True, alpha=0.3)
    
    axes[-1, 0].set_xlabel('相对帧数 (0=角速度峰值)')
    axes[-1, 1].set_xlabel('相对帧数')
    axes[-1, 2].set_xlabel('相对帧数')
    
    plt.suptitle('向心加速度分解：理论值 vs 实测值 vs 残差', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "shock_centripetal_decomp.png"), dpi=150, bbox_inches='tight')
    print(f"分解图已保存: shock_centripetal_decomp.png")
    plt.close()


def plot_residual_overlay(all_hits_data):
    """叠加所有击球的残差波形，看击球时刻残差是否有一致的尖峰"""
    fig, axes = plt.subplots(2, 2, figsize=(16, 10))
    
    pre, post = 40, 30
    residual_stack = []
    jerk_residual_stack = []
    accel_residual_ax = []
    
    for session_id, df, hit in all_hits_data:
        w = compute_theoretical_centripetal(df, hit['idx'], pre=pre, post=post)
        if len(w) == pre + post:
            residual_stack.append(w['residual_g'].values)
            jerk_residual_stack.append(w['jerk_residual'].values)
            
            # 各轴的二阶差分（寻找冲击脉冲）
            rel = w['rel'].values
            axes[0, 0].plot(rel, w['residual_g'], alpha=0.2, color='purple')
            axes[0, 1].plot(rel, w['jerk_residual'], alpha=0.2, color='coral')
    
    rel_range = np.arange(-pre, post)
    
    if residual_stack:
        mean_res = np.mean(residual_stack, axis=0)
        std_res = np.std(residual_stack, axis=0)
        axes[0, 0].plot(rel_range, mean_res, 'red', linewidth=2.5, label='平均残差')
        axes[0, 0].fill_between(rel_range, mean_res - std_res, mean_res + std_res,
                                 alpha=0.2, color='red', label='±1σ')
    
    if jerk_residual_stack:
        mean_jerk_res = np.mean(jerk_residual_stack, axis=0)
        axes[0, 1].plot(rel_range, mean_jerk_res, 'red', linewidth=2.5, label='平均 jerk 残差')
    
    for ax in [axes[0, 0], axes[0, 1]]:
        ax.axvline(0, color='black', linestyle='--', alpha=0.7, label='角速度峰值')
        ax.grid(True, alpha=0.3)
        ax.legend(fontsize=9)
    
    axes[0, 0].set_title('加速度残差叠加 (实测 − 理论)')
    axes[0, 0].set_ylabel('残差 (g)')
    axes[0, 1].set_title('Jerk残差叠加')
    axes[0, 1].set_ylabel('Jerk残差 (g/s)')
    
    # 下排：残差统计
    # 击球时刻附近 vs 远离击球时的残差分布对比
    hit_residuals = []      # 击球前后±3帧
    non_hit_residuals = []  # 远离击球的帧
    
    for res in residual_stack:
        hit_zone = res[pre-3:pre+3]  # 击球前后3帧
        non_hit_zone = np.concatenate([res[:pre-15], res[pre+15:]])
        hit_residuals.extend(hit_zone)
        non_hit_residuals.extend(non_hit_zone)
    
    ax = axes[1, 0]
    ax.hist(hit_residuals, bins=40, alpha=0.7, color='coral', density=True,
           label=f'击球±3帧 (n={len(hit_residuals)})')
    ax.hist(non_hit_residuals, bins=40, alpha=0.5, color='steelblue', density=True,
           label=f'远离击球 (n={len(non_hit_residuals)})')
    ax.set_xlabel('残差 (g)')
    ax.set_ylabel('概率密度')
    ax.set_title('残差分布：击球时 vs 非击球时')
    ax.legend()
    
    # 统计检验
    hit_res_abs = np.abs(hit_residuals)
    non_hit_res_abs = np.abs(non_hit_residuals)
    
    ax = axes[1, 1]
    data = [hit_res_abs, non_hit_res_abs]
    bp = ax.boxplot(data, tick_labels=['击球±3帧', '远离击球'],
                    patch_artist=True, widths=0.5)
    bp['boxes'][0].set_facecolor('#FF9999')
    bp['boxes'][1].set_facecolor('#9999FF')
    ax.set_ylabel('|残差| (g)')
    ax.set_title('残差绝对值对比')
    
    hit_mean = np.mean(hit_res_abs)
    non_hit_mean = np.mean(non_hit_res_abs)
    ax.text(0.5, 0.95, f'击球: {hit_mean:.2f}g\n非击球: {non_hit_mean:.2f}g\n比值: {hit_mean/non_hit_mean:.2f}x',
           transform=ax.transAxes, fontsize=11, verticalalignment='top',
           bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))
    
    plt.suptitle('击球冲击残差分析：去除向心力后是否存在冲击信号？', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "shock_residual_analysis.png"), dpi=150, bbox_inches='tight')
    print(f"残差分析图已保存: shock_residual_analysis.png")
    plt.close()
    
    return hit_residuals, non_hit_residuals


def plot_single_frame_spike(all_hits_data):
    """
    专门检查击球时刻有没有单帧尖峰（冲击脉冲）
    方法：对加速度做3帧中位数平滑，然后看 原始-平滑 的差距
    """
    fig, axes = plt.subplots(2, 2, figsize=(16, 10))
    
    pre, post = 30, 20
    spike_at_hit = []     # 击球帧的spike强度
    spike_away = []       # 非击球帧的spike强度
    spike_profiles = []   # 击球附近的spike时序
    
    for session_id, df, hit in all_hits_data:
        start = max(0, hit['idx'] - pre)
        end = min(len(df), hit['idx'] + post)
        w = df.iloc[start:end].copy()
        if len(w) < pre + post:
            continue
        
        accel = w['accel_mag'].values
        
        # 3点中位数平滑
        smoothed = np.copy(accel)
        for j in range(1, len(accel)-1):
            smoothed[j] = np.median(accel[j-1:j+2])
        
        # spike = 原始 - 平滑
        spike = accel - smoothed
        spike_abs = np.abs(spike)
        
        rel = np.arange(-pre, post)
        axes[0, 0].plot(rel, spike_abs, alpha=0.2, color='coral')
        
        if len(spike_abs) == pre + post:
            spike_profiles.append(spike_abs)
            spike_at_hit.append(spike_abs[pre])  # 击球帧
            # 远离击球的帧
            away_indices = list(range(0, pre-10)) + list(range(pre+10, len(spike_abs)))
            spike_away.extend(spike_abs[away_indices])
    
    rel_range = np.arange(-pre, post)
    
    if spike_profiles:
        mean_spike = np.mean(spike_profiles, axis=0)
        axes[0, 0].plot(rel_range, mean_spike, 'red', linewidth=2.5, label='平均 spike')
    
    axes[0, 0].axvline(0, color='black', linestyle='--', alpha=0.7)
    axes[0, 0].set_title('单帧尖峰强度 (|原始 − 3点中位数|)')
    axes[0, 0].set_ylabel('Spike (g)')
    axes[0, 0].set_xlabel('相对帧数')
    axes[0, 0].legend()
    axes[0, 0].grid(True, alpha=0.3)
    
    # spike 在击球帧 vs 非击球帧的分布
    ax = axes[0, 1]
    ax.hist(spike_at_hit, bins=30, alpha=0.7, color='coral', density=True,
           label=f'击球帧 (n={len(spike_at_hit)})')
    ax.hist(spike_away, bins=30, alpha=0.5, color='steelblue', density=True,
           label=f'非击球帧 (n={len(spike_away)})')
    ax.set_xlabel('|Spike| (g)')
    ax.set_ylabel('概率密度')
    ax.set_title('单帧尖峰分布对比')
    ax.legend()
    
    # 分析各轴独立的spike
    axis_spikes_hit = {'ax': [], 'ay': [], 'az': []}
    axis_spikes_away = {'ax': [], 'ay': [], 'az': []}
    
    for session_id, df, hit in all_hits_data:
        start = max(0, hit['idx'] - pre)
        end = min(len(df), hit['idx'] + post)
        if end - start < pre + post:
            continue
        
        for axis_name, col in [('ax', 'ax_g'), ('ay', 'ay_g'), ('az', 'az_g')]:
            vals = df[col].iloc[start:end].values
            smoothed = np.copy(vals)
            for j in range(1, len(vals)-1):
                smoothed[j] = np.median(vals[j-1:j+2])
            spike = np.abs(vals - smoothed)
            
            axis_spikes_hit[axis_name].append(spike[pre])
            away_indices = list(range(0, pre-10)) + list(range(pre+10, len(spike)))
            axis_spikes_away[axis_name].extend(spike[away_indices])
    
    ax = axes[1, 0]
    x_pos = [0, 1, 2]
    for xi, axis_name in enumerate(['ax', 'ay', 'az']):
        hit_vals = axis_spikes_hit[axis_name]
        away_vals = axis_spikes_away[axis_name]
        hit_mean = np.mean(hit_vals)
        away_mean = np.mean(away_vals)
        
        ax.bar(xi - 0.15, hit_mean, 0.3, color='coral', alpha=0.8,
              label='击球帧' if xi == 0 else '')
        ax.bar(xi + 0.15, away_mean, 0.3, color='steelblue', alpha=0.8,
              label='非击球帧' if xi == 0 else '')
        ax.text(xi, max(hit_mean, away_mean) + 0.02, 
               f'{hit_mean/away_mean:.2f}x' if away_mean > 0 else '-',
               ha='center', fontsize=10)
    
    ax.set_xticks(x_pos)
    ax.set_xticklabels(['ax (拍长轴)', 'ay', 'az'])
    ax.set_ylabel('平均 |Spike| (g)')
    ax.set_title('各轴单帧尖峰：击球 vs 非击球')
    ax.legend()
    
    # 关键数值总结
    ax = axes[1, 1]
    ax.axis('off')
    
    hit_spike_mean = np.mean(spike_at_hit) if spike_at_hit else 0
    away_spike_mean = np.mean(spike_away) if spike_away else 0
    ratio = hit_spike_mean / away_spike_mean if away_spike_mean > 0 else 0
    
    summary = [
        "单帧冲击脉冲分析结果",
        "=" * 35,
        f"击球帧 spike 均值: {hit_spike_mean:.3f} g",
        f"非击球帧 spike 均值: {away_spike_mean:.3f} g",
        f"比值: {ratio:.2f}x",
        "",
        f"击球帧 spike 最大: {max(spike_at_hit):.3f} g" if spike_at_hit else "",
        f"击球帧 spike 中位数: {np.median(spike_at_hit):.3f} g" if spike_at_hit else "",
        "",
        "分析说明:",
        f"  采样周期 = 16ms",
        f"  网球冲击持续时间 ≈ 4-5ms",
        f"  冲击被采样到的概率 ≈ {5/16*100:.0f}%",
        "",
        "结论:",
    ]
    
    if ratio > 2.0:
        summary.append("  ✅ 击球帧有显著冲击脉冲")
        summary.append(f"     ({ratio:.1f}x 高于背景)")
    elif ratio > 1.3:
        summary.append("  ⚠️ 击球帧有微弱冲击信号")
        summary.append(f"     ({ratio:.1f}x 略高于背景)")
    else:
        summary.append("  ❌ 击球帧无明显冲击脉冲")
        summary.append("     被采样率限制掩盖")
    
    ax.text(0.05, 0.95, '\n'.join(summary), transform=ax.transAxes,
           fontsize=11, verticalalignment='top', fontfamily='monospace',
           bbox=dict(boxstyle='round', facecolor='lightyellow', alpha=0.9))
    
    plt.suptitle('单帧冲击脉冲检测（3点中位数滤波法）', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "shock_spike_analysis.png"), dpi=150, bbox_inches='tight')
    print(f"尖峰分析图已保存: shock_spike_analysis.png")
    plt.close()


def plot_accel_vs_omega_squared(all_hits_data):
    """
    最直接的方法：绘制 |a| vs ω² 的散点图
    如果加速度完全来自向心力：|a| ∝ ω²，应该是线性关系
    如果击球冲击带来额外加速度，击球点附近会偏离线性
    """
    fig, axes = plt.subplots(1, 3, figsize=(18, 5))
    
    # 收集所有帧的数据
    all_omega2 = []
    all_accel = []
    all_is_hit = []
    
    for session_id, df, hit in all_hits_data:
        pre, post = 40, 30
        start = max(0, hit['idx'] - pre)
        end = min(len(df), hit['idx'] + post)
        w = df.iloc[start:end]
        
        omega2 = (w['omega_total']**2).values
        accel = w['accel_mag'].values
        is_hit = np.zeros(len(w), dtype=bool)
        hit_local = hit['idx'] - start
        # 标记击球帧附近±2帧
        for j in range(max(0, hit_local-2), min(len(w), hit_local+3)):
            is_hit[j] = True
        
        all_omega2.extend(omega2)
        all_accel.extend(accel)
        all_is_hit.extend(is_hit)
    
    all_omega2 = np.array(all_omega2)
    all_accel = np.array(all_accel)
    all_is_hit = np.array(all_is_hit)
    
    # 左图：全部帧 ω² vs |a|
    ax = axes[0]
    ax.scatter(all_omega2[~all_is_hit], all_accel[~all_is_hit], 
              s=3, alpha=0.1, color='steelblue', label='非击球帧')
    ax.scatter(all_omega2[all_is_hit], all_accel[all_is_hit],
              s=20, alpha=0.7, color='red', label='击球±2帧', zorder=5)
    
    # 理论线：a = ω²R/g + 1 (重力偏移)
    omega2_line = np.linspace(0, all_omega2.max(), 100)
    a_theory = omega2_line * RADIUS / 9.81 + 1.0
    ax.plot(omega2_line, a_theory, 'g--', linewidth=2, label=f'理论 a=ω²R/g+1')
    
    ax.set_xlabel('ω² (rad²/s²)')
    ax.set_ylabel('|a| (g)')
    ax.set_title('ω² vs |a| 全帧散点')
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3)
    
    # 中图：残差沿 ω² 的分布
    ax = axes[1]
    a_predicted = all_omega2 * RADIUS / 9.81 + 1.0
    residual = all_accel - a_predicted
    
    ax.scatter(all_omega2[~all_is_hit], residual[~all_is_hit],
              s=3, alpha=0.1, color='steelblue', label='非击球帧')
    ax.scatter(all_omega2[all_is_hit], residual[all_is_hit],
              s=20, alpha=0.7, color='red', label='击球±2帧', zorder=5)
    ax.axhline(0, color='green', linestyle='--', alpha=0.5)
    ax.set_xlabel('ω² (rad²/s²)')
    ax.set_ylabel('残差 (g)')
    ax.set_title('残差 = |a| − 理论值')
    ax.legend(fontsize=8)
    ax.grid(True, alpha=0.3)
    
    # 右图：击球帧 vs 非击球帧的残差分布（仅高ω区域）
    ax = axes[2]
    high_omega_mask = all_omega2 > 200  # 仅看挥拍高速段
    
    hit_high = residual[all_is_hit & high_omega_mask]
    non_hit_high = residual[~all_is_hit & high_omega_mask]
    
    if len(hit_high) > 0 and len(non_hit_high) > 0:
        ax.hist(non_hit_high, bins=40, alpha=0.5, color='steelblue', density=True,
               label=f'非击球@高ω (n={len(non_hit_high)})')
        ax.hist(hit_high, bins=20, alpha=0.7, color='red', density=True,
               label=f'击球@高ω (n={len(hit_high)})')
        
        ax.text(0.95, 0.95, 
               f'击球残差: {np.mean(hit_high):.2f}±{np.std(hit_high):.2f}g\n'
               f'非击球残差: {np.mean(non_hit_high):.2f}±{np.std(non_hit_high):.2f}g',
               transform=ax.transAxes, fontsize=10, verticalalignment='top',
               horizontalalignment='right',
               bbox=dict(boxstyle='round', facecolor='wheat', alpha=0.8))
    
    ax.set_xlabel('残差 (g)')
    ax.set_ylabel('概率密度')
    ax.set_title('高角速度区域残差分布')
    ax.legend(fontsize=8)
    
    plt.suptitle('加速度 vs ω²关系：偏离理论线 = 非向心力分量', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "shock_omega2_vs_accel.png"), dpi=150, bbox_inches='tight')
    print(f"ω² vs 加速度图已保存: shock_omega2_vs_accel.png")
    plt.close()


def plot_per_axis_impact_signature(all_hits_data):
    """
    分析各轴的击球冲击特征
    关键思路：向心加速度主要在径向(拍长轴方向)，击球冲击力在法向(垂直拍面)
    如果能看到法向（垂直拍面方向）有额外的脉冲，就是击球冲击
    """
    fig, axes = plt.subplots(3, 2, figsize=(16, 12))
    
    pre, post = 30, 20
    
    # 收集各轴的二阶差分（检测冲击的更灵敏方式）
    ax_d2_profiles = []
    ay_d2_profiles = []
    az_d2_profiles = []
    
    for session_id, df, hit in all_hits_data:
        start = max(0, hit['idx'] - pre)
        end = min(len(df), hit['idx'] + post)
        w = df.iloc[start:end]
        
        if len(w) < pre + post:
            continue
        
        rel = np.arange(-pre, post)
        
        for vals, profiles, ax_pair, name in [
            (w['ax_g'].values, ax_d2_profiles, (axes[0, 0], axes[0, 1]), 'ax'),
            (w['ay_g'].values, ay_d2_profiles, (axes[1, 0], axes[1, 1]), 'ay'),
            (w['az_g'].values, az_d2_profiles, (axes[2, 0], axes[2, 1]), 'az'),
        ]:
            # 二阶差分 = 加速度的变化率的变化率
            d2 = np.diff(vals, 2)
            d2_padded = np.concatenate([[0], d2, [0]])
            profiles.append(d2_padded)
            
            ax_pair[0].plot(rel, vals, alpha=0.15, color='steelblue')
    
    # 绘制平均波形和二阶差分
    for profiles, ax_pair, name in [
        (ax_d2_profiles, (axes[0, 0], axes[0, 1]), 'ax (拍长轴)'),
        (ay_d2_profiles, (axes[1, 0], axes[1, 1]), 'ay'),
        (az_d2_profiles, (axes[2, 0], axes[2, 1]), 'az'),
    ]:
        rel_range = np.arange(-pre, post)
        
        if profiles:
            # 二阶差分叠加
            for p in profiles:
                axes_right = ax_pair[1]
                axes_right.plot(rel_range, np.abs(p), alpha=0.15, color='coral')
            
            mean_d2 = np.mean(np.abs(profiles), axis=0)
            ax_pair[1].plot(rel_range, mean_d2, 'red', linewidth=2.5, label='平均 |d²a|')
        
        ax_pair[0].axvline(0, color='black', linestyle='--', alpha=0.7)
        ax_pair[0].set_ylabel(f'{name} (g)')
        ax_pair[0].set_title(f'{name} 原始波形')
        ax_pair[0].grid(True, alpha=0.3)
        
        ax_pair[1].axvline(0, color='black', linestyle='--', alpha=0.7)
        ax_pair[1].set_ylabel(f'|d²{name}| (g/帧²)')
        ax_pair[1].set_title(f'{name} 二阶差分（冲击灵敏度）')
        ax_pair[1].legend(fontsize=9)
        ax_pair[1].grid(True, alpha=0.3)
    
    axes[-1, 0].set_xlabel('相对帧数')
    axes[-1, 1].set_xlabel('相对帧数')
    
    plt.suptitle('各轴加速度二阶差分（冲击脉冲检测）', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig(str(DATA_DIR / "shock_per_axis_d2.png"), dpi=150, bbox_inches='tight')
    print(f"各轴二阶差分图已保存: shock_per_axis_d2.png")
    plt.close()


def print_quantitative_summary(all_hits_data):
    """打印定量结论"""
    
    # 收集统计
    hit_frame_residuals = []
    non_hit_frame_residuals = []
    hit_spikes = []
    non_hit_spikes = []
    
    max_measured = []  # 实测峰值
    max_theoretical = []  # 理论峰值
    
    for session_id, df, hit in all_hits_data:
        w = compute_theoretical_centripetal(df, hit['idx'], pre=40, post=30)
        if len(w) < 70:
            continue
        
        # 残差
        res = w['residual_g'].values
        hit_frame_residuals.append(res[40])  # 击球帧
        non_hit_frame_residuals.extend(np.concatenate([res[:25], res[55:]]))
        
        # 单帧spike
        accel = w['accel_mag'].values
        smoothed = np.copy(accel)
        for j in range(1, len(accel)-1):
            smoothed[j] = np.median(accel[j-1:j+2])
        spike = np.abs(accel - smoothed)
        hit_spikes.append(spike[40])
        non_hit_spikes.extend(np.concatenate([spike[:25], spike[55:]]))
        
        # 峰值对比
        max_measured.append(np.max(accel[35:45]))
        max_theoretical.append(np.max(w['a_theory_g'].values[35:45]))
    
    print("\n" + "="*70)
    print("击球冲击信号分析 —— 定量结论")
    print("="*70)
    
    print(f"\n总击球数: {len(all_hits_data)}")
    
    print(f"\n--- 1. 向心力理论值 vs 实测值 ---")
    print(f"  击球帧实测加速度峰值: {np.mean(max_measured):.2f} ± {np.std(max_measured):.2f} g")
    print(f"  击球帧理论加速度峰值: {np.mean(max_theoretical):.2f} ± {np.std(max_theoretical):.2f} g")
    excess = np.array(max_measured) - np.array(max_theoretical)
    print(f"  超出理论部分: {np.mean(excess):.2f} ± {np.std(excess):.2f} g")
    print(f"  超出比例: {np.mean(excess)/np.mean(max_theoretical)*100:.1f}%")
    
    print(f"\n--- 2. 击球帧残差 vs 非击球帧残差 ---")
    h_mean = np.mean(np.abs(hit_frame_residuals))
    n_mean = np.mean(np.abs(non_hit_frame_residuals))
    print(f"  击球帧 |残差|: {h_mean:.3f} g")
    print(f"  非击球帧 |残差|: {n_mean:.3f} g")
    print(f"  比值: {h_mean/n_mean:.2f}x")
    
    print(f"\n--- 3. 单帧脉冲(spike)检测 ---")
    hs_mean = np.mean(hit_spikes)
    ns_mean = np.mean(non_hit_spikes)
    print(f"  击球帧 spike: {hs_mean:.3f} g")
    print(f"  非击球帧 spike: {ns_mean:.3f} g")
    print(f"  比值: {hs_mean/ns_mean:.2f}x")
    
    print(f"\n--- 4. 物理分析 ---")
    print(f"  采样周期: 16ms (62.5Hz)")
    print(f"  网球-拍面接触时间: 约 4-5ms")
    print(f"  冲击刚好落在某个采样点的概率: ~{5/16*100:.0f}%")
    print(f"  避震器安装位置: 底部纬弦中间")
    print(f"  → 冲击从甜区到避震器传导距离: ~30-40cm 的弦+拍框")
    print(f"  → 冲击经弦/框传导后会被大幅衰减和展宽")
    
    print(f"\n{'='*70}")
    print("综合结论")
    print("="*70)
    
    has_excess = np.mean(excess) > 1.0
    has_spike = hs_mean / ns_mean > 1.5
    
    if has_excess:
        print(f"\n✅ 实测加速度在击球时超出向心力理论值 {np.mean(excess):.1f}g ({np.mean(excess)/np.mean(max_theoretical)*100:.0f}%)")
        print(f"   → 存在非向心力来源的加速度分量")
    else:
        print(f"\n❌ 实测加速度在击球时与向心力理论值差异很小 ({np.mean(excess):.1f}g)")
        print(f"   → 加速度几乎完全由向心力贡献")
    
    if has_spike:
        print(f"\n✅ 击球帧有可检测的单帧脉冲 ({hs_mean/ns_mean:.1f}x)")
    else:
        print(f"\n❌ 击球帧无显著单帧脉冲 ({hs_mean/ns_mean:.1f}x)")
        print(f"   → 16ms采样间隔无法可靠捕获4-5ms的冲击脉冲")
    
    print(f"\n对后续功能的影响:")
    print(f"  击球检测: 角速度方法已足够，加速度可辅助 → ✅ 可行")
    print(f"  球速测量: 当前靠 ω×R 计算拍头速度，本质是挥拍速度而非球速")
    print(f"            球速 = f(拍头速度, 击球位置, 球拍旋转) ≈ 0.6-0.8 × 拍头速度")
    if has_excess:
        print(f"            冲击加速度的大小可作为击球效率的修正因子")
    print(f"  击球位置: 需要振动模式分析，需要 ≥480Hz 采样率 → ⚠️ 当前不可行")


def main():
    print("="*70)
    print("击球冲击vs挥拍向心力 —— 分离分析")
    print("="*70)
    
    rawdata_files = sorted(glob.glob(str(DATA_DIR / "rawdata_*.csv")))
    all_hits_data = []
    
    for raw_file in rawdata_files:
        session_id = Path(raw_file).stem.replace("rawdata_", "")
        df = load_rawdata(raw_file)
        hits = detect_hits(df)
        for h in hits:
            all_hits_data.append((session_id, df, h))
    
    print(f"\n共加载 {len(all_hits_data)} 次击球")
    
    print_quantitative_summary(all_hits_data)
    
    print("\n\n生成可视化...")
    plot_centripetal_decomposition(all_hits_data)
    plot_residual_overlay(all_hits_data)
    plot_single_frame_spike(all_hits_data)
    plot_accel_vs_omega_squared(all_hits_data)
    plot_per_axis_impact_signature(all_hits_data)
    
    print("\n分析完成。")


if __name__ == "__main__":
    main()
