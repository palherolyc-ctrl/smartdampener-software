#!/usr/bin/env python3
"""验证用户三点观察：
1. ax 饱和是由 ωyz 向心力导致，掉拍头→发力阶段 ax 可用
2. ay≈-1g → ax≈-1g 的过渡 = 掉拍头导致 x 轴转为垂直
3. 有掉拍头：发力方向沿 x 轴为主；无掉拍头：发力分散在 xyz
"""
import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from test_analysis import load_raw_csv, SWING_THRESHOLD, MEDIAN_WINDOW, PEAK_DROP_RATIO, PEAK_CONFIRM_FRAMES
from pathlib import Path
import numpy as np
import pandas as pd
import matplotlib
import matplotlib.pyplot as plt

matplotlib.rcParams['font.sans-serif'] = ['SimHei', 'Microsoft YaHei', 'DejaVu Sans']
matplotlib.rcParams['axes.unicode_minus'] = False

R = 0.30

def detect_hits(df):
    timestamps = df['t'].values
    omega_yz = df['omega_yz'].values
    n = len(df)
    omega_yz_smooth = pd.Series(omega_yz).rolling(
        MEDIAN_WINDOW, center=True, min_periods=1).median().values
    hits = []
    state = 'IDLE'
    swing_start_idx = -1
    peak_omega = 0.0
    peak_idx = -1
    drop_confirm = 0
    cooldown_t = 0
    for i in range(n):
        t = timestamps[i]
        w = omega_yz_smooth[i]
        if state == 'IDLE':
            if w >= SWING_THRESHOLD:
                state = 'SWING'; swing_start_idx = i; peak_omega = w; peak_idx = i; drop_confirm = 0
        elif state == 'SWING':
            if t - timestamps[swing_start_idx] > 2000: state = 'IDLE'; continue
            if w > peak_omega: peak_omega = w; peak_idx = i; drop_confirm = 0; continue
            if peak_omega > 0 and (peak_omega - w) / peak_omega >= PEAK_DROP_RATIO:
                drop_confirm += 1
                if drop_confirm >= PEAK_CONFIRM_FRAMES:
                    hits.append({'num': len(hits)+1, 'swing_start_idx': swing_start_idx,
                                 'peak_idx': peak_idx, 'hit_idx': i, 'peak_omega': peak_omega,
                                 'speed_kmh': peak_omega * R * 3.6})
                    state = 'COOLDOWN'; cooldown_t = t
            else: drop_confirm = 0
        elif state == 'COOLDOWN':
            if t - cooldown_t >= 3000: state = 'IDLE'
    return hits


def analyze_observations(df, hits, label):
    """分析三个观察点"""
    timestamps = df['t'].values
    ax_g = df['accel_x'].values
    ay_g = df['accel_y'].values
    az_g = df['accel_z'].values
    omega_yz = df['omega_yz'].values

    print(f"\n{'='*110}")
    print(f"  {label} ({len(hits)} hits)")
    print(f"{'='*110}")

    results = []

    for h in hits:
        si = h['swing_start_idx']
        pi = h['peak_idx']
        t_swing = timestamps[si]
        t_peak = timestamps[pi]

        # ─── 观察1: ax 饱和前窗口（swing_start 前 800ms 到 ax 首次饱和） ───
        # 找 swing_start 前 800ms 为起点
        pre_start_t = t_swing - 800
        mask_pre = (timestamps >= pre_start_t) & (timestamps < t_swing)
        pre_indices = np.where(mask_pre)[0]

        # swing_start 到 peak 之间, 找 ax 饱和点
        swing_range = np.arange(si, pi+1)
        swing_ax = np.abs(ax_g[swing_range])
        sat_mask = swing_ax > 15.0
        if np.any(sat_mask):
            first_sat_local = np.argmax(sat_mask)
            sat_idx = swing_range[first_sat_local]
            t_saturation = timestamps[sat_idx]
            time_swing_to_sat = t_saturation - t_swing
        else:
            sat_idx = pi
            t_saturation = t_peak
            time_swing_to_sat = t_peak - t_swing

        # ax 可用窗口: pre_start 到 saturation
        usable_mask = (timestamps >= pre_start_t) & (timestamps <= t_saturation)
        usable_indices = np.where(usable_mask)[0]

        # ─── 观察2: 重力从 ay 转移到 ax 的过程 ───
        # 在 swing_start 前 1000ms 到 swing_start 的窗口中分析
        wide_pre_t = t_swing - 1000
        wide_mask = (timestamps >= wide_pre_t) & (timestamps <= t_swing)
        wide_indices = np.where(wide_mask)[0]

        if len(wide_indices) > 5:
            wide_ax = ax_g[wide_indices]
            wide_ay = ay_g[wide_indices]
            wide_az = az_g[wide_indices]
            wide_t = timestamps[wide_indices]

            # 重力矢量分析: 分前半段和后半段
            half = len(wide_indices) // 2
            early_ax_mean = np.mean(wide_ax[:half])
            early_ay_mean = np.mean(wide_ay[:half])
            early_az_mean = np.mean(wide_az[:half])
            late_ax_mean = np.mean(wide_ax[half:])
            late_ay_mean = np.mean(wide_ay[half:])
            late_az_mean = np.mean(wide_az[half:])

            # 重力在各轴的变化
            delta_ax = late_ax_mean - early_ax_mean
            delta_ay = late_ay_mean - early_ay_mean
            delta_az = late_az_mean - early_az_mean

            # ax 绝对值增大 = x 轴更接近重力方向(拍头下垂)
            ax_gravity_increased = abs(late_ax_mean) > abs(early_ax_mean)

            # 计算重力在 x 轴上的占比变化
            early_g_total = np.sqrt(early_ax_mean**2 + early_ay_mean**2 + early_az_mean**2)
            late_g_total = np.sqrt(late_ax_mean**2 + late_ay_mean**2 + late_az_mean**2)
            early_x_ratio = abs(early_ax_mean) / max(early_g_total, 0.01)
            late_x_ratio = abs(late_ax_mean) / max(late_g_total, 0.01)
        else:
            early_ax_mean = late_ax_mean = 0
            early_ay_mean = late_ay_mean = 0
            delta_ax = delta_ay = delta_az = 0
            early_x_ratio = late_x_ratio = 0
            ax_gravity_increased = False

        # ─── 观察3: 发力启动方向 ───
        # swing_start 后 150ms（ω 还不太大，向心力有限）的加速度分布
        force_window_ms = 150
        force_mask = (timestamps >= t_swing) & (timestamps <= t_swing + force_window_ms)
        force_indices = np.where(force_mask)[0]

        if len(force_indices) > 2:
            # 减去静态重力分量（用 swing_start 前 100ms 的均值）
            static_mask = (timestamps >= t_swing - 100) & (timestamps < t_swing)
            static_idx = np.where(static_mask)[0]
            if len(static_idx) > 1:
                static_ax = np.mean(ax_g[static_idx])
                static_ay = np.mean(ay_g[static_idx])
                static_az = np.mean(az_g[static_idx])
            else:
                static_ax = ax_g[si]
                static_ay = ay_g[si]
                static_az = az_g[si]

            # 动态加速度 = 测量值 - 静态重力
            dyn_ax = ax_g[force_indices] - static_ax
            dyn_ay = ay_g[force_indices] - static_ay
            dyn_az = az_g[force_indices] - static_az

            # 各轴动态加速度的 RMS
            rms_ax = np.sqrt(np.mean(dyn_ax**2))
            rms_ay = np.sqrt(np.mean(dyn_ay**2))
            rms_az = np.sqrt(np.mean(dyn_az**2))
            rms_total = np.sqrt(rms_ax**2 + rms_ay**2 + rms_az**2)

            # x 轴占比
            if rms_total > 0.1:
                x_force_ratio = rms_ax / rms_total * 100
                y_force_ratio = rms_ay / rms_total * 100
                z_force_ratio = rms_az / rms_total * 100
            else:
                x_force_ratio = y_force_ratio = z_force_ratio = 33.3

            # 各轴峰值（绝对值）
            peak_dyn_ax = np.max(np.abs(dyn_ax))
            peak_dyn_ay = np.max(np.abs(dyn_ay))
            peak_dyn_az = np.max(np.abs(dyn_az))
        else:
            rms_ax = rms_ay = rms_az = rms_total = 0
            x_force_ratio = y_force_ratio = z_force_ratio = 33.3
            peak_dyn_ax = peak_dyn_ay = peak_dyn_az = 0

        result = {
            'num': h['num'], 'speed_kmh': h['speed_kmh'],
            # 观察1
            'time_swing_to_sat_ms': time_swing_to_sat,
            # 观察2
            'early_ax': early_ax_mean, 'early_ay': early_ay_mean, 'early_az': early_az_mean,
            'late_ax': late_ax_mean, 'late_ay': late_ay_mean, 'late_az': late_az_mean,
            'delta_ax': delta_ax, 'delta_ay': delta_ay,
            'early_x_ratio': early_x_ratio, 'late_x_ratio': late_x_ratio,
            'x_ratio_change': late_x_ratio - early_x_ratio,
            'ax_gravity_increased': ax_gravity_increased,
            # 观察3
            'rms_ax': rms_ax, 'rms_ay': rms_ay, 'rms_az': rms_az,
            'x_force_ratio': x_force_ratio, 'y_force_ratio': y_force_ratio, 'z_force_ratio': z_force_ratio,
            'peak_dyn_ax': peak_dyn_ax, 'peak_dyn_ay': peak_dyn_ay, 'peak_dyn_az': peak_dyn_az,
        }
        results.append(result)

        print(f"\n  #{h['num']:2d}  speed={h['speed_kmh']:.1f}km/h")
        print(f"    [观察1] swing→饱和: {time_swing_to_sat:.0f}ms (ax 可用窗口)")
        print(f"    [观察2] 重力转移: ax: {early_ax_mean:+.3f}→{late_ax_mean:+.3f}g (Δ={delta_ax:+.3f})  "
              f"ay: {early_ay_mean:+.3f}→{late_ay_mean:+.3f}g (Δ={delta_ay:+.3f})")
        print(f"            x轴重力占比: {early_x_ratio:.1%} → {late_x_ratio:.1%} (Δ={late_x_ratio-early_x_ratio:+.1%})  "
              f"{'✅ ax增大' if ax_gravity_increased else '❌ ax未增大'}")
        print(f"    [观察3] 发力方向(前150ms): ax_rms={rms_ax:.2f}g  ay_rms={rms_ay:.2f}g  az_rms={rms_az:.2f}g")
        print(f"            占比: x={x_force_ratio:.1f}%  y={y_force_ratio:.1f}%  z={z_force_ratio:.1f}%  "
              f"{'⭐ x主导' if x_force_ratio > 50 else '🔀 分散'}")

    return results


# ═══════════════════════════════════════════════════════════
# 主程序
# ═══════════════════════════════════════════════════════════
data_dir = Path('test data')
files = sorted(data_dir.glob('rawdata_20260331_*.csv'))

all_results = {}
labels_map = {
    'rawdata_20260331_095418.csv': '有掉拍头',
    'rawdata_20260331_095659.csv': '无掉拍头',
}

for f in files:
    df = load_raw_csv(f)
    hits = detect_hits(df)
    label = labels_map.get(f.name, f.stem)
    results = analyze_observations(df, hits, label)
    # 过滤异常低速击球
    results = [r for r in results if r['speed_kmh'] > 30]
    all_results[f.name] = results

# ═══════════════════════════════════════════════════════════
# 汇总对比
# ═══════════════════════════════════════════════════════════
groups = list(all_results.keys())
if len(groups) >= 2:
    g1, g2 = groups[0], groups[1]
    r1, r2 = all_results[g1], all_results[g2]

    print(f"\n\n{'#'*110}")
    print(f"  汇总对比")
    print(f"{'#'*110}")

    features = [
        ('time_swing_to_sat_ms', '[观察1] swing→饱和 (ms)', '.0f'),
        ('x_ratio_change', '[观察2] x轴重力占比变化', '+.1%'),
        ('delta_ax', '[观察2] ax 变化量 (g)', '+.3f'),
        ('delta_ay', '[观察2] ay 变化量 (g)', '+.3f'),
        ('late_x_ratio', '[观察2] swing时x轴重力占比', '.1%'),
        ('x_force_ratio', '[观察3] x轴发力占比 (%)', '.1f'),
        ('y_force_ratio', '[观察3] y轴发力占比 (%)', '.1f'),
        ('z_force_ratio', '[观察3] z轴发力占比 (%)', '.1f'),
        ('peak_dyn_ax', '[观察3] ax峰值动态加速度 (g)', '.2f'),
        ('peak_dyn_ay', '[观察3] ay峰值动态加速度 (g)', '.2f'),
        ('peak_dyn_az', '[观察3] az峰值动态加速度 (g)', '.2f'),
    ]

    print(f"\n{'特征':<35s}  {'有掉拍头':<30s}  {'无掉拍头':<30s}  {'区分?'}")
    print(f"{'─'*115}")

    for feat, name, fmt in features:
        v1 = [r[feat] for r in r1]
        v2 = [r[feat] for r in r2]
        range1 = f"[{min(v1):{fmt}}~{max(v1):{fmt}}] μ={np.mean(v1):{fmt}}"
        range2 = f"[{min(v2):{fmt}}~{max(v2):{fmt}}] μ={np.mean(v2):{fmt}}"
        overlap = max(min(v1), min(v2)) <= min(max(v1), max(v2))
        overlap_str = '重叠' if overlap else '✅ 分离'
        print(f"  {name:<33s}  {range1:<30s}  {range2:<30s}  {overlap_str}")

    # ─── 观察2 的统计检验 ───
    print(f"\n  [观察2] ax 重力增大的击球比例:")
    inc1 = sum(1 for r in r1 if r['ax_gravity_increased'])
    inc2 = sum(1 for r in r2 if r['ax_gravity_increased'])
    print(f"    有掉拍头: {inc1}/{len(r1)} ({inc1/len(r1)*100:.0f}%)")
    print(f"    无掉拍头: {inc2}/{len(r2)} ({inc2/len(r2)*100:.0f}%)")

    # ─── 观察3 的统计 ───
    print(f"\n  [观察3] x轴发力主导(>50%)的击球比例:")
    xdom1 = sum(1 for r in r1 if r['x_force_ratio'] > 50)
    xdom2 = sum(1 for r in r2 if r['x_force_ratio'] > 50)
    print(f"    有掉拍头: {xdom1}/{len(r1)} ({xdom1/len(r1)*100:.0f}%)")
    print(f"    无掉拍头: {xdom2}/{len(r2)} ({xdom2/len(r2)*100:.0f}%)")


    # ═══════════════════════════════════════════════════════════
    # 可视化：全样本波形叠加
    # ═══════════════════════════════════════════════════════════

    # 图1: 所有击球的 ax, ay, az 在 swing_start 对齐后的叠加
    fig, axes = plt.subplots(2, 3, figsize=(20, 10), sharey='row')
    colors = {'有掉拍头': '#2196F3', '无掉拍头': '#FF5722'}

    for gi, (fname, label_short) in enumerate([(g1, '有掉拍头'), (g2, '无掉拍头')]):
        df = load_raw_csv(data_dir / fname)
        hits_all = detect_hits(df)
        hits_filtered = [h for h in hits_all if h['speed_kmh'] > 30]
        color = colors[label_short]

        timestamps = df['t'].values
        ax_g = df['accel_x'].values
        ay_g = df['accel_y'].values
        az_g = df['accel_z'].values

        for h in hits_filtered:
            si = h['swing_start_idx']
            t_swing = timestamps[si]
            # 前800ms到后400ms
            mask = (timestamps >= t_swing - 800) & (timestamps <= t_swing + 400)
            idx = np.where(mask)[0]
            t_rel = timestamps[idx] - t_swing

            axes[gi, 0].plot(t_rel, ax_g[idx], color=color, alpha=0.4, linewidth=1.5)
            axes[gi, 1].plot(t_rel, ay_g[idx], color=color, alpha=0.4, linewidth=1.5)
            axes[gi, 2].plot(t_rel, az_g[idx], color=color, alpha=0.4, linewidth=1.5)

        for j in range(3):
            axes[gi, j].axvline(0, color='orange', linestyle='--', alpha=0.7, label='swing_start')
            axes[gi, j].axhline(0, color='gray', linestyle='-', alpha=0.2)
            axes[gi, j].grid(True, alpha=0.3)
            axes[gi, j].set_xlim(-800, 400)

    axes[0, 0].set_title('ax (长轴)', fontsize=12)
    axes[0, 1].set_title('ay', fontsize=12)
    axes[0, 2].set_title('az', fontsize=12)
    axes[0, 0].set_ylabel('有掉拍头\n加速度 (g)', fontsize=11)
    axes[1, 0].set_ylabel('无掉拍头\n加速度 (g)', fontsize=11)
    for j in range(3):
        axes[1, j].set_xlabel('时间 (ms, 以 swing_start 为 0)', fontsize=10)

    plt.suptitle('全样本加速度波形叠加（以 swing_start 对齐）', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig('test data/obs_accel_overlay.png', dpi=150, bbox_inches='tight')
    print(f"\n图已保存: test data/obs_accel_overlay.png")
    plt.close()

    # 图2: 发力方向散点图
    fig2, axes2 = plt.subplots(1, 2, figsize=(14, 6))

    for gi, (fname, label_short) in enumerate([(g1, '有掉拍头'), (g2, '无掉拍头')]):
        results = all_results[fname]
        color = colors[label_short]

        x_ratios = [r['x_force_ratio'] for r in results]
        y_ratios = [r['y_force_ratio'] for r in results]
        z_ratios = [r['z_force_ratio'] for r in results]

        # 三角散点: x vs y vs z 占比
        axes2[0].scatter(x_ratios, y_ratios, c=color, s=100, alpha=0.7, label=label_short, zorder=3)
        axes2[1].scatter(x_ratios, z_ratios, c=color, s=100, alpha=0.7, label=label_short, zorder=3)

    axes2[0].set_xlabel('x轴发力占比 (%)', fontsize=12)
    axes2[0].set_ylabel('y轴发力占比 (%)', fontsize=12)
    axes2[0].set_title('发力方向: x vs y', fontsize=12)
    axes2[0].axvline(50, color='gray', linestyle=':', alpha=0.4)
    axes2[0].legend(fontsize=10)
    axes2[0].grid(True, alpha=0.3)

    axes2[1].set_xlabel('x轴发力占比 (%)', fontsize=12)
    axes2[1].set_ylabel('z轴发力占比 (%)', fontsize=12)
    axes2[1].set_title('发力方向: x vs z', fontsize=12)
    axes2[1].axvline(50, color='gray', linestyle=':', alpha=0.4)
    axes2[1].legend(fontsize=10)
    axes2[1].grid(True, alpha=0.3)

    plt.suptitle('发力启动方向对比 (swing_start 后 150ms)', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig('test data/obs_force_direction.png', dpi=150, bbox_inches='tight')
    print(f"图已保存: test data/obs_force_direction.png")
    plt.close()

    # 图3: 重力转移 - x轴重力占比在掉拍头前后的变化
    fig3, ax3 = plt.subplots(1, 1, figsize=(10, 6))

    for gi, (fname, label_short) in enumerate([(g1, '有掉拍头'), (g2, '无掉拍头')]):
        results = all_results[fname]
        color = colors[label_short]
        early = [r['early_x_ratio']*100 for r in results]
        late = [r['late_x_ratio']*100 for r in results]

        for e, l in zip(early, late):
            ax3.annotate('', xy=(1+gi*2, l), xytext=(0+gi*2, e),
                        arrowprops=dict(arrowstyle='->', color=color, alpha=0.5, lw=1.5))
        ax3.scatter([0+gi*2]*len(early), early, c=color, s=60, alpha=0.6, marker='o')
        ax3.scatter([1+gi*2]*len(late), late, c=color, s=60, alpha=0.6, marker='s')

    ax3.set_xticks([0, 1, 2, 3])
    ax3.set_xticklabels(['有掉拍头\n(前期)', '有掉拍头\n(后期)', '无掉拍头\n(前期)', '无掉拍头\n(后期)'])
    ax3.set_ylabel('x轴承担的重力占比 (%)', fontsize=12)
    ax3.set_title('掉拍头过程中 x 轴重力占比的变化\n(前期=swing前500ms, 后期=swing前250ms)', fontsize=13)
    ax3.grid(True, alpha=0.3)
    plt.tight_layout()
    plt.savefig('test data/obs_gravity_transfer.png', dpi=150, bbox_inches='tight')
    print(f"图已保存: test data/obs_gravity_transfer.png")
    plt.close()
