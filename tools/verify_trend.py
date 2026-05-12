"""验证预缓冲期间 ax 变化趋势是否能更好区分掉拍头"""
import csv, math, os
import numpy as np

GYRO_SENSITIVITY = 0.140
ACCEL_SENSITIVITY = 0.000488
DEG_TO_RAD = math.pi / 180
SWING_START_THRESHOLD = 5
PEAK_DROP_RATIO = 0.40
SWING_TIMEOUT = 2000
COOLDOWN_DURATION = 3000
MIN_OUTPUT_SPEED_KMH = 40
SAMPLE_PERIOD = 16
PRE_BUFFER_DURATION = 500
POST_HIT_DURATION = 200
DEFAULT_RADIUS = 0.30

preBufferSize = math.ceil(PRE_BUFFER_DURATION / SAMPLE_PERIOD)
postHitFrames_count = math.ceil(POST_HIT_DURATION / SAMPLE_PERIOD)

def load_raw(path):
    frames = []
    with open(path, 'r') as f:
        for row in csv.DictReader(f):
            frames.append({
                't': int(row['Time_ms']),
                'gx': int(row['GX']), 'gy': int(row['GY']), 'gz': int(row['GZ']),
                'ax': int(row['AX']), 'ay': int(row['AY']), 'az': int(row['AZ']),
            })
    return frames

def simulate(frames):
    """返回每次击球时的预缓冲帧（用于后续多种指标分析）"""
    state = 'IDLE'
    preBuffer = []
    swingFrames = []
    peakOmega = peakOmegaY = peakOmegaZ = peakTime = swingStartTime = cooldownStartTime = 0
    preBufferCount = dropConfirmCount = postHitRemaining = 0
    omegaWindow = []
    hits = []

    def mf(val):
        nonlocal omegaWindow
        omegaWindow.append(val)
        if len(omegaWindow) > 3: omegaWindow.pop(0)
        s = sorted(omegaWindow)
        return s[len(s)//2]

    for raw in frames:
        t = raw['t']
        oy = raw['gy'] * GYRO_SENSITIVITY * DEG_TO_RAD
        oz = raw['gz'] * GYRO_SENSITIVITY * DEG_TO_RAD
        ax = round(raw['ax'] * ACCEL_SENSITIVITY, 2)
        ay = round(raw['ay'] * ACCEL_SENSITIVITY, 2)
        az = round(raw['az'] * ACCEL_SENSITIVITY, 2)
        fd = {'ax': ax, 'ay': ay, 'az': az, 'timestamp': t}
        oyz = math.sqrt(oy**2 + oz**2)

        if postHitRemaining > 0:
            postHitRemaining -= 1
            if state == 'COOLDOWN' and t - cooldownStartTime >= COOLDOWN_DURATION:
                state = 'IDLE'
            continue

        if state == 'IDLE':
            preBuffer.append(fd)
            if len(preBuffer) > preBufferSize: preBuffer.pop(0)
            mf(oyz)
            if oyz >= SWING_START_THRESHOLD:
                state = 'SWING'; swingStartTime = t
                peakOmega = oyz; peakOmegaY = oy; peakOmegaZ = oz; peakTime = t
                dropConfirmCount = 0
                swingFrames = list(preBuffer)
                preBufferCount = len(swingFrames)
        elif state == 'SWING':
            swingFrames.append(fd)
            if t - swingStartTime > SWING_TIMEOUT:
                state = 'IDLE'; swingFrames = []; dropConfirmCount = 0; continue
            sm = mf(oyz)
            if sm > peakOmega:
                peakOmega = sm; peakOmegaY = oy; peakOmegaZ = oz; peakTime = t
                dropConfirmCount = 0; continue
            dr = (peakOmega - sm) / peakOmega if peakOmega > 0 else 0
            if dr >= PEAK_DROP_RATIO:
                dropConfirmCount += 1
                if dropConfirmCount < 3: continue
            else:
                dropConfirmCount = 0; continue
            if dropConfirmCount >= 3:
                sMs = DEFAULT_RADIUS * peakOmega; sKmh = sMs * 3.6
                if sKmh < MIN_OUTPUT_SPEED_KMH:
                    state = 'IDLE'; swingFrames = []; continue
                # 保存预缓冲帧用于分析
                pre_frames = swingFrames[:preBufferCount]
                hits.append({
                    'speed_kmh': round(sKmh, 1),
                    'pre_frames': pre_frames,
                    'preBufferCount': preBufferCount,
                })
                state = 'COOLDOWN'; cooldownStartTime = t
                postHitRemaining = postHitFrames_count
        elif state == 'COOLDOWN':
            if t - cooldownStartTime >= COOLDOWN_DURATION: state = 'IDLE'
    return hits


def compute_metrics(pre_frames):
    """对预缓冲帧计算多种掉拍头候选指标"""
    n = len(pre_frames)
    if n < 4:
        return None

    axs = [f['ax'] for f in pre_frames]
    ays = [f['ay'] for f in pre_frames]
    azs = [f['az'] for f in pre_frames]
    ts = [f['timestamp'] for f in pre_frames]

    # --- 方案A: 当前方案 - 末尾200ms的 |ax| / |a_total| ---
    win = math.ceil(200 / SAMPLE_PERIOD)
    si = max(0, n - win)
    mx = np.mean(axs[si:])
    my = np.mean(ays[si:])
    mz = np.mean(azs[si:])
    mag = math.sqrt(mx**2 + my**2 + mz**2)
    score_A = abs(mx) / mag * 100 if mag > 0.1 else 0

    # --- 方案B: 前半 vs 后半 |ax| 差值 ---
    mid = n // 2
    ax_first_half = np.mean([abs(x) for x in axs[:mid]])
    ax_second_half = np.mean([abs(x) for x in axs[mid:]])
    delta_ax = ax_second_half - ax_first_half  # >0 表示后半段 ax 绝对值增大

    # --- 方案C: ax 线性回归斜率 ---
    t_arr = np.array(ts, dtype=float)
    t_arr = t_arr - t_arr[0]  # 归零
    ax_arr = np.array(axs, dtype=float)
    # ax 可能是负的（拍头朝下时 ax < 0），所以用 |ax| 的斜率
    abs_ax_arr = np.abs(ax_arr)
    if len(t_arr) > 1 and t_arr[-1] > t_arr[0]:
        slope_abs_ax = np.polyfit(t_arr, abs_ax_arr, 1)[0] * 1000  # per second
    else:
        slope_abs_ax = 0

    # --- 方案D: ax 原始值的斜率（保留符号） ---
    if len(t_arr) > 1 and t_arr[-1] > t_arr[0]:
        slope_ax_raw = np.polyfit(t_arr, ax_arr, 1)[0] * 1000
    else:
        slope_ax_raw = 0

    # --- 方案E: gravity ratio 变化量（前1/3 vs 后1/3） ---
    third = max(1, n // 3)
    def gravity_ratio_segment(start, end):
        sx = np.mean(axs[start:end])
        sy = np.mean(ays[start:end])
        sz = np.mean(azs[start:end])
        m = math.sqrt(sx**2 + sy**2 + sz**2)
        return abs(sx) / m * 100 if m > 0.1 else 0
    gr_first = gravity_ratio_segment(0, third)
    gr_last = gravity_ratio_segment(n - third, n)
    delta_gr = gr_last - gr_first

    # --- 方案F: ay→ax 转移量（ay减小+ax增大 = 掉拍头特征） ---
    ay_first = np.mean(ays[:mid])
    ay_second = np.mean(ays[mid:])
    transfer = (abs(mx) - abs(np.mean(axs[:mid]))) + (abs(ay_first) - abs(ay_second))

    return {
        'A_gravity_ratio': round(score_A, 1),
        'B_delta_abs_ax': round(delta_ax, 3),
        'C_slope_abs_ax': round(slope_abs_ax, 3),
        'D_slope_ax_raw': round(slope_ax_raw, 3),
        'E_delta_gravity_ratio': round(delta_gr, 1),
        'F_ay_ax_transfer': round(transfer, 3),
    }


if __name__ == '__main__':
    td = os.path.join(os.path.dirname(__file__), '..', 'test data')

    groups = [
        ('有掉拍头', 'rawdata_20260405_140831.csv'),
        ('无掉拍头', 'rawdata_20260405_140943.csv'),
    ]

    all_results = {}
    for label, fn in groups:
        path = os.path.join(td, fn)
        hits = simulate(load_raw(path))
        results = []
        for h in hits:
            m = compute_metrics(h['pre_frames'])
            if m:
                m['speed'] = h['speed_kmh']
                results.append(m)
        all_results[label] = results

    # 打印各指标对比
    metrics = ['A_gravity_ratio', 'B_delta_abs_ax', 'C_slope_abs_ax', 
               'D_slope_ax_raw', 'E_delta_gravity_ratio', 'F_ay_ax_transfer']
    metric_names = {
        'A_gravity_ratio': 'A: |ax|/|a| 末尾200ms (当前方案)',
        'B_delta_abs_ax': 'B: Δ|ax| (后半-前半)',
        'C_slope_abs_ax': 'C: |ax| 线性斜率 (/s)',
        'D_slope_ax_raw': 'D: ax 原始斜率 (/s)',
        'E_delta_gravity_ratio': 'E: Δ重力比 (后1/3-前1/3)',
        'F_ay_ax_transfer': 'F: ay→ax 转移量',
    }

    for mk in metrics:
        print(f"\n{'='*60}")
        print(f"  {metric_names[mk]}")
        print(f"{'='*60}")
        for label in ['有掉拍头', '无掉拍头']:
            vals = [r[mk] for r in all_results[label]]
            if vals:
                print(f"  {label}: {vals}")
                print(f"    min={min(vals):.2f}, max={max(vals):.2f}, mean={np.mean(vals):.2f}, std={np.std(vals):.2f}")

        # 分离度评估
        v1 = [r[mk] for r in all_results['有掉拍头']]
        v2 = [r[mk] for r in all_results['无掉拍头']]
        if v1 and v2:
            m1, m2 = np.mean(v1), np.mean(v2)
            s1, s2 = np.std(v1), np.std(v2)
            # Cohen's d
            pooled_std = math.sqrt((s1**2 + s2**2) / 2)
            d = abs(m1 - m2) / pooled_std if pooled_std > 0 else 0
            # 重叠
            lo = max(min(v1), min(v2))
            hi = min(max(v1), max(v2))
            if lo <= hi:
                in1 = sum(1 for x in v1 if lo <= x <= hi)
                in2 = sum(1 for x in v2 if lo <= x <= hi)
                ov_pct = (in1 + in2) / (len(v1) + len(v2)) * 100
            else:
                ov_pct = 0
            print(f"  → Cohen's d = {d:.2f} ({'强' if d>=0.8 else '中' if d>=0.5 else '弱'}), 重叠率={ov_pct:.0f}%")
