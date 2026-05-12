#!/usr/bin/env python3
"""分析 ax 在饱和前的信号特征，探索掉拍头检测可行性

核心假设（用户提出）：
  掉拍头幅度取决于发力时 x 轴（拍杆长轴）是否垂直于地面。
  如果 x 轴垂直地面（拍头朝上/下），重力沿 x 轴分量 ≈ ±1g；
  如果 x 轴水平，重力沿 x 轴分量 ≈ 0g。

分析策略：
  1. 挥拍起始时刻的 ax 值 → 反映击球准备姿态中 x 轴与重力方向的夹角
  2. 挥拍起始前静态窗口的 ax 均值 → 更稳定地反映初始姿态
  3. 从挥拍起始到 ax 饱和（|ax|>15g）前的 ax 变化趋势
  4. 两组数据的对比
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
SATURATION_THRESHOLD = 15.0  # g, 认为接近饱和的阈值


def detect_hits(df):
    """检测击球，返回包含索引信息的击球列表"""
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
                state = 'SWING'
                swing_start_idx = i
                peak_omega = w
                peak_idx = i
                drop_confirm = 0
        elif state == 'SWING':
            if t - timestamps[swing_start_idx] > 2000:
                state = 'IDLE'; continue
            if w > peak_omega:
                peak_omega = w; peak_idx = i; drop_confirm = 0; continue
            if peak_omega > 0 and (peak_omega - w) / peak_omega >= PEAK_DROP_RATIO:
                drop_confirm += 1
                if drop_confirm >= PEAK_CONFIRM_FRAMES:
                    speed_kmh = peak_omega * R * 3.6
                    hits.append({
                        'num': len(hits) + 1,
                        'swing_start_idx': swing_start_idx,
                        'peak_idx': peak_idx,
                        'hit_idx': i,
                        'peak_omega': peak_omega,
                        'speed_kmh': speed_kmh,
                    })
                    state = 'COOLDOWN'; cooldown_t = t
            else:
                drop_confirm = 0
        elif state == 'COOLDOWN':
            if t - cooldown_t >= 3000:
                state = 'IDLE'
    return hits


def analyze_presaturation(df, hits, label):
    """分析每次击球中 ax 饱和前的特征"""
    timestamps = df['t'].values
    ax_g = df['accel_x'].values
    ay_g = df['accel_y'].values
    az_g = df['accel_z'].values
    omega_yz = df['omega_yz'].values
    wx_vals = df['omega_x'].values

    print(f"\n{'='*100}")
    print(f"  {label} — ax 饱和前分析 ({len(hits)} hits)")
    print(f"{'='*100}")

    results = []

    for h in hits:
        si = h['swing_start_idx']
        pi = h['peak_idx']
        t_swing_start = timestamps[si]

        # ─── 1. 静态窗口：挥拍起始前 200ms 的 ax 均值（反映初始姿态）───
        static_window_ms = 200
        mask_static = (timestamps >= t_swing_start - static_window_ms) & (timestamps < t_swing_start)
        static_indices = np.where(mask_static)[0]

        if len(static_indices) > 2:
            ax_static_mean = np.mean(ax_g[static_indices])
            ax_static_std = np.std(ax_g[static_indices])
            ay_static_mean = np.mean(ay_g[static_indices])
            az_static_mean = np.mean(az_g[static_indices])
            # 重力向量在 x 轴上的投影 → 反映 x 轴与重力方向的夹角
            gravity_total = np.sqrt(ax_static_mean**2 + ay_static_mean**2 + az_static_mean**2)
            if gravity_total > 0.5:
                x_gravity_ratio = abs(ax_static_mean) / gravity_total  # 0→x水平, 1→x竖直
                x_angle_deg = np.degrees(np.arccos(np.clip(x_gravity_ratio, 0, 1)))  # 与重力的夹角
            else:
                x_gravity_ratio = 0
                x_angle_deg = 90
        else:
            ax_static_mean = ax_g[si]
            ax_static_std = 0
            ay_static_mean = ay_g[si]
            az_static_mean = az_g[si]
            x_gravity_ratio = 0
            x_angle_deg = 90

        # ─── 2. 挥拍起始时刻的 ax ───
        ax_at_start = ax_g[si]

        # ─── 3. 从挥拍起始到饱和前的 ax 轨迹 ───
        swing_ax = ax_g[si:pi+1]
        swing_t = timestamps[si:pi+1]
        swing_t_rel = swing_t - t_swing_start  # 相对时间

        # 找到第一个 |ax| > SATURATION_THRESHOLD 的时刻
        sat_mask = np.abs(swing_ax) > SATURATION_THRESHOLD
        if np.any(sat_mask):
            first_sat_idx = np.argmax(sat_mask)  # 第一个饱和帧的局部索引
            time_to_saturation = swing_t_rel[first_sat_idx]
            # 饱和前的 ax 序列
            presат_ax = swing_ax[:first_sat_idx]
            presat_t = swing_t_rel[:first_sat_idx]
        else:
            first_sat_idx = len(swing_ax)
            time_to_saturation = swing_t_rel[-1] if len(swing_t_rel) > 0 else 0
            presат_ax = swing_ax
            presat_t = swing_t_rel

        # 饱和前 ax 的统计
        if len(presат_ax) > 2:
            presat_ax_mean = np.mean(presат_ax)
            presat_ax_max = np.max(presат_ax)
            presat_ax_min = np.min(presат_ax)
            presat_ax_range = presat_ax_max - presat_ax_min
            # ax 的变化趋势（线性拟合斜率）
            if len(presат_ax) > 3:
                slope = np.polyfit(presat_t, presат_ax, 1)[0]  # g/ms
            else:
                slope = 0
        else:
            presat_ax_mean = ax_at_start
            presat_ax_max = ax_at_start
            presat_ax_min = ax_at_start
            presat_ax_range = 0
            slope = 0

        # ─── 4. ωx 特征（对照） ───
        swing_wx = wx_vals[si:pi+1]
        peak_wx = np.max(np.abs(swing_wx))

        result = {
            'num': h['num'],
            'speed_kmh': h['speed_kmh'],
            'ax_static_mean': ax_static_mean,
            'ax_static_std': ax_static_std,
            'ay_static_mean': ay_static_mean,
            'az_static_mean': az_static_mean,
            'x_gravity_ratio': x_gravity_ratio,
            'x_angle_deg': x_angle_deg,
            'ax_at_start': ax_at_start,
            'presat_ax_mean': presat_ax_mean,
            'presat_ax_range': presat_ax_range,
            'presat_ax_slope': slope,
            'time_to_saturation_ms': time_to_saturation,
            'presat_frames': len(presат_ax),
            'peak_wx': peak_wx,
        }
        results.append(result)

        print(f"\n  #{h['num']:2d}  speed={h['speed_kmh']:.1f}km/h")
        print(f"       静态窗口(前200ms): ax={ax_static_mean:+.3f}g ± {ax_static_std:.3f}  "
              f"ay={ay_static_mean:+.3f}g  az={az_static_mean:+.3f}g")
        print(f"       x轴与重力夹角:     {x_angle_deg:.1f}° (ratio={x_gravity_ratio:.3f})")
        print(f"       挥拍起始时 ax:     {ax_at_start:+.3f}g")
        print(f"       饱和前({len(presат_ax)}帧, {time_to_saturation:.0f}ms): "
              f"ax均值={presat_ax_mean:+.3f}g  范围=[{presat_ax_min:+.3f}, {presat_ax_max:+.3f}]g  "
              f"斜率={slope:+.5f} g/ms")
        print(f"       ωx_peak={peak_wx:.1f} rad/s")

    return results


# ═══════════════════════════════════════════════════════════
# 主程序
# ═══════════════════════════════════════════════════════════
data_dir = Path('test data')
files = sorted(data_dir.glob('rawdata_20260331_*.csv'))
print(f"找到 {len(files)} 个数据文件")

all_results = {}
all_dfs = {}
all_hits = {}
labels = {
    'rawdata_20260331_095418.csv': '有掉拍头 (deliberate drop)',
    'rawdata_20260331_095659.csv': '无掉拍头 (no drop)',
}

for f in files:
    df = load_raw_csv(f)
    hits = detect_hits(df)
    label = labels.get(f.name, f.stem)
    results = analyze_presaturation(df, hits, label)
    all_results[f.name] = results
    all_dfs[f.name] = df
    all_hits[f.name] = hits


# ═══════════════════════════════════════════════════════════
# 对比汇总
# ═══════════════════════════════════════════════════════════
print(f"\n\n{'#'*100}")
print(f"  两组数据对比汇总")
print(f"{'#'*100}")

groups = list(all_results.keys())
if len(groups) >= 2:
    g1, g2 = groups[0], groups[1]
    r1, r2 = all_results[g1], all_results[g2]

    # 提取关键特征
    features = [
        ('ax_static_mean', 'ax 静态均值 (g)', '.3f'),
        ('x_angle_deg', 'x轴与重力夹角 (°)', '.1f'),
        ('ax_at_start', 'ax 挥拍起始 (g)', '.3f'),
        ('presat_ax_mean', 'ax 饱和前均值 (g)', '.3f'),
        ('presat_ax_range', 'ax 饱和前范围 (g)', '.3f'),
        ('presat_ax_slope', 'ax 饱和前斜率 (g/ms)', '.5f'),
        ('time_to_saturation_ms', '到饱和时间 (ms)', '.0f'),
        ('peak_wx', 'ωx peak (rad/s)', '.1f'),
    ]

    print(f"\n{'特征':<25s}  {'有掉拍头':<35s}  {'无掉拍头':<35s}  {'重叠?'}")
    print(f"{'─'*120}")

    for feat, name, fmt in features:
        v1 = [r[feat] for r in r1]
        v2 = [r[feat] for r in r2]
        range1 = f"[{min(v1):{fmt}} ~ {max(v1):{fmt}}] μ={np.mean(v1):{fmt}}"
        range2 = f"[{min(v2):{fmt}} ~ {max(v2):{fmt}}] μ={np.mean(v2):{fmt}}"
        # 检查重叠
        overlap = max(min(v1), min(v2)) <= min(max(v1), max(v2))
        overlap_str = '重叠' if overlap else '✅ 分离'
        print(f"  {name:<23s}  {range1:<35s}  {range2:<35s}  {overlap_str}")


# ═══════════════════════════════════════════════════════════
# 可视化
# ═══════════════════════════════════════════════════════════
if len(groups) >= 2:
    fig, axes = plt.subplots(2, 3, figsize=(18, 10))

    colors = {'有掉拍头': '#2196F3', '无掉拍头': '#FF5722'}

    for gi, (fname, label_short) in enumerate([(g1, '有掉拍头'), (g2, '无掉拍头')]):
        results = all_results[fname]
        color = colors[label_short]

        # 散点: ax_static_mean
        ax_vals = [r['ax_static_mean'] for r in results]
        axes[0, 0].scatter([label_short]*len(ax_vals), ax_vals,
                          c=color, s=80, alpha=0.7, zorder=3)
        axes[0, 0].set_ylabel('ax 静态均值 (g)')
        axes[0, 0].set_title('挥拍前静态 ax（反映x轴与重力夹角）')

        # 散点: x_angle_deg
        angle_vals = [r['x_angle_deg'] for r in results]
        axes[0, 1].scatter([label_short]*len(angle_vals), angle_vals,
                          c=color, s=80, alpha=0.7, zorder=3)
        axes[0, 1].set_ylabel('x轴与重力夹角 (°)')
        axes[0, 1].set_title('x轴与重力方向的夹角')

        # 散点: presat_ax_range
        range_vals = [r['presat_ax_range'] for r in results]
        axes[0, 2].scatter([label_short]*len(range_vals), range_vals,
                          c=color, s=80, alpha=0.7, zorder=3)
        axes[0, 2].set_ylabel('ax 饱和前范围 (g)')
        axes[0, 2].set_title('ax 饱和前动态范围')

        # 散点: presat_ax_slope
        slope_vals = [r['presat_ax_slope'] for r in results]
        axes[1, 0].scatter([label_short]*len(slope_vals), slope_vals,
                          c=color, s=80, alpha=0.7, zorder=3)
        axes[1, 0].set_ylabel('ax 斜率 (g/ms)')
        axes[1, 0].set_title('ax 饱和前变化斜率')

        # 散点: time_to_saturation
        time_vals = [r['time_to_saturation_ms'] for r in results]
        axes[1, 1].scatter([label_short]*len(time_vals), time_vals,
                          c=color, s=80, alpha=0.7, zorder=3)
        axes[1, 1].set_ylabel('时间 (ms)')
        axes[1, 1].set_title('从挥拍起始到 ax 饱和的时间')

        # 对照: peak_wx
        wx_vals = [r['peak_wx'] for r in results]
        axes[1, 2].scatter([label_short]*len(wx_vals), wx_vals,
                          c=color, s=80, alpha=0.7, zorder=3)
        axes[1, 2].set_ylabel('ωx peak (rad/s)')
        axes[1, 2].set_title('ωx 峰值（对照）')

    for ax in axes.flat:
        ax.grid(True, alpha=0.3)

    plt.suptitle('ax 饱和前特征对比：有掉拍头 vs 无掉拍头', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig('test data/ax_presaturation_comparison.png', dpi=150)
    print(f"\n图表已保存: test data/ax_presaturation_comparison.png")
    plt.show()
    plt.close()

    # ─── 第二张图：挥拍起始时刻前后的 ax 波形对比 ───
    fig2, axes2 = plt.subplots(2, 1, figsize=(16, 10), sharex=True)

    for gi, (fname, label_short) in enumerate([(g1, '有掉拍头'), (g2, '无掉拍头')]):
        df = all_dfs[fname]
        hits = all_hits[fname]
        color = colors[label_short]

        ax_plot = axes2[gi]
        for h in hits:
            si = h['swing_start_idx']
            # 前500ms 到 后300ms
            pre = max(0, si - 16)  # ~500ms at 33Hz
            post = min(len(df)-1, si + 10)  # ~300ms
            t_rel = df['t'].values[pre:post+1] - df['t'].values[si]
            ax_vals = df['accel_x'].values[pre:post+1]
            ax_plot.plot(t_rel, ax_vals, alpha=0.5, color=color, linewidth=1.5)

        ax_plot.axvline(0, color='black', linestyle='--', alpha=0.5, label='挥拍起始')
        ax_plot.axhline(0, color='gray', linestyle=':', alpha=0.3)
        ax_plot.set_ylabel('ax (g)')
        ax_plot.set_title(f'{label_short} — 挥拍起始前后的 ax 波形 (叠加)')
        ax_plot.legend()
        ax_plot.grid(True, alpha=0.3)
        ax_plot.set_ylim(-5, 5)

    axes2[1].set_xlabel('相对挥拍起始的时间 (ms)')
    plt.suptitle('ax 波形在挥拍起始时刻的对比', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig('test data/ax_waveform_at_swing_start.png', dpi=150)
    print(f"图表已保存: test data/ax_waveform_at_swing_start.png")
    plt.show()
    plt.close()

    # ─── 第三张图：完整挥拍 ax 波形（标注饱和点）───
    fig3, axes3 = plt.subplots(2, 1, figsize=(16, 10), sharex=True)

    for gi, (fname, label_short) in enumerate([(g1, '有掉拍头'), (g2, '无掉拍头')]):
        df = all_dfs[fname]
        hits = all_hits[fname]
        color = colors[label_short]

        ax_plot = axes3[gi]
        for h in hits:
            si = h['swing_start_idx']
            pi = h['peak_idx']
            swing_t = df['t'].values[si:pi+1] - df['t'].values[si]
            swing_ax = df['accel_x'].values[si:pi+1]

            ax_plot.plot(swing_t, swing_ax, alpha=0.5, color=color, linewidth=1.5)

            # 标注饱和点
            sat_mask = np.abs(swing_ax) > SATURATION_THRESHOLD
            if np.any(sat_mask):
                first_sat = np.argmax(sat_mask)
                ax_plot.plot(swing_t[first_sat], swing_ax[first_sat], 'x',
                           color='red', markersize=8, markeredgewidth=2)

        ax_plot.axhline(SATURATION_THRESHOLD, color='red', linestyle=':', alpha=0.4, label=f'饱和线 ±{SATURATION_THRESHOLD}g')
        ax_plot.axhline(-SATURATION_THRESHOLD, color='red', linestyle=':', alpha=0.4)
        ax_plot.set_ylabel('ax (g)')
        ax_plot.set_title(f'{label_short} — 完整挥拍相 ax 波形 (红×=饱和点)')
        ax_plot.legend()
        ax_plot.grid(True, alpha=0.3)

    axes3[1].set_xlabel('相对挥拍起始的时间 (ms)')
    plt.suptitle('完整挥拍 ax 波形 + 饱和标记', fontsize=14, fontweight='bold')
    plt.tight_layout()
    plt.savefig('test data/ax_full_swing_with_saturation.png', dpi=150)
    print(f"图表已保存: test data/ax_full_swing_with_saturation.png")
    plt.show()
    plt.close()
