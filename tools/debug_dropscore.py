"""Debug: simulate HitDetector on raw data to diagnose DropScore=0 issue"""
import csv, math, sys, os

# Config matching config.js
GYRO_SENSITIVITY = 0.140      # dps/LSB
ACCEL_SENSITIVITY = 0.000488  # g/LSB
DEG_TO_RAD = math.pi / 180
SWING_START_THRESHOLD = 5     # rad/s
PEAK_DROP_RATIO = 0.40
SWING_TIMEOUT = 2000          # ms
COOLDOWN_DURATION = 3000      # ms
MIN_OUTPUT_SPEED_KMH = 40
SAMPLE_PERIOD = 16
PRE_BUFFER_DURATION = 500
POST_HIT_DURATION = 200
DROP_STATIC_WINDOW = 200
DEFAULT_RADIUS = 0.30

preBufferSize = math.ceil(PRE_BUFFER_DURATION / SAMPLE_PERIOD)
postHitFrames = math.ceil(POST_HIT_DURATION / SAMPLE_PERIOD)

def load_raw(path):
    frames = []
    with open(path, 'r') as f:
        reader = csv.DictReader(f)
        for row in reader:
            frames.append({
                't': int(row['Time_ms']),
                'gx': int(row['GX']), 'gy': int(row['GY']), 'gz': int(row['GZ']),
                'ax': int(row['AX']), 'ay': int(row['AY']), 'az': int(row['AZ']),
            })
    return frames

def simulate(frames):
    state = 'IDLE'
    preBuffer = []
    swingFrames = []
    peakOmega = 0
    peakOmegaY = 0
    peakOmegaZ = 0
    peakTime = 0
    swingStartTime = 0
    cooldownStartTime = 0
    preBufferCount = 0
    dropConfirmCount = 0
    omegaWindow = []
    postHitRemaining = 0
    hits = []

    def median_filter(val):
        nonlocal omegaWindow
        omegaWindow.append(val)
        if len(omegaWindow) > 3:
            omegaWindow.pop(0)
        s = sorted(omegaWindow)
        return s[len(s)//2]

    for raw in frames:
        t = raw['t']
        omega_x = raw['gx'] * GYRO_SENSITIVITY * DEG_TO_RAD
        omega_y = raw['gy'] * GYRO_SENSITIVITY * DEG_TO_RAD
        omega_z = raw['gz'] * GYRO_SENSITIVITY * DEG_TO_RAD
        ax_g = round(raw['ax'] * ACCEL_SENSITIVITY, 2)
        ay_g = round(raw['ay'] * ACCEL_SENSITIVITY, 2)
        az_g = round(raw['az'] * ACCEL_SENSITIVITY, 2)

        fd = {'wx': round(omega_x,2), 'wy': round(omega_y,2), 'wz': round(omega_z,2),
              'ax': ax_g, 'ay': ay_g, 'az': az_g, 'timestamp': t}

        omegaYZ = math.sqrt(omega_y**2 + omega_z**2)

        # Post-hit recording
        if postHitRemaining > 0:
            postHitRemaining -= 1
            if state == 'COOLDOWN' and t - cooldownStartTime >= COOLDOWN_DURATION:
                state = 'IDLE'
            continue

        if state == 'IDLE':
            preBuffer.append(fd)
            if len(preBuffer) > preBufferSize:
                preBuffer.pop(0)
            median_filter(omegaYZ)
            if omegaYZ >= SWING_START_THRESHOLD:
                state = 'SWING'
                swingStartTime = t
                peakOmega = omegaYZ
                peakOmegaY = omega_y
                peakOmegaZ = omega_z
                peakTime = t
                dropConfirmCount = 0
                swingFrames = list(preBuffer)
                preBufferCount = len(swingFrames)
                print(f"  [t={t}] IDLE→SWING, ωyz={omegaYZ:.1f}, preBufferCount={preBufferCount}")

        elif state == 'SWING':
            swingFrames.append(fd)
            if t - swingStartTime > SWING_TIMEOUT:
                state = 'IDLE'
                swingFrames = []
                dropConfirmCount = 0
                continue

            smoothed = median_filter(omegaYZ)
            if smoothed > peakOmega:
                peakOmega = smoothed
                peakOmegaY = omega_y
                peakOmegaZ = omega_z
                peakTime = t
                dropConfirmCount = 0
                continue

            dropRatio = (peakOmega - smoothed) / peakOmega if peakOmega > 0 else 0
            if dropRatio >= PEAK_DROP_RATIO:
                dropConfirmCount += 1
                if dropConfirmCount < 3:
                    continue
            else:
                dropConfirmCount = 0
                continue

            if dropConfirmCount >= 3:
                speedMs = DEFAULT_RADIUS * peakOmega
                speedKmh = speedMs * 3.6
                if speedKmh < MIN_OUTPUT_SPEED_KMH:
                    state = 'IDLE'
                    swingFrames = []
                    continue

                # Analyze drop
                ds = analyze_drop(swingFrames, preBufferCount)
                hits.append({
                    'speed_kmh': round(speedKmh, 1),
                    'peakOmega': round(peakOmega, 2),
                    'preBufferCount': preBufferCount,
                    'dropScore': ds['dropScore'],
                    'dropAngleDeg': ds['dropAngleDeg'],
                })
                print(f"  [t={t}] HIT! speed={speedKmh:.1f} km/h, dropScore={ds['dropScore']}%, preCount={preBufferCount}")

                state = 'COOLDOWN'
                cooldownStartTime = t
                postHitRemaining = postHitFrames

        elif state == 'COOLDOWN':
            if t - cooldownStartTime >= COOLDOWN_DURATION:
                state = 'IDLE'

    return hits


def analyze_drop(swingFrames, preBufferCount):
    if preBufferCount < 3:
        print(f"    [DropAnalysis] preBufferCount={preBufferCount} < 3, returning default")
        return {'dropScore': 0, 'dropAngleDeg': 90}

    staticWindowFrames = math.ceil(DROP_STATIC_WINDOW / SAMPLE_PERIOD)
    startIdx = max(0, preBufferCount - staticWindowFrames)
    endIdx = preBufferCount

    sumAx = sumAy = sumAz = 0
    count = 0
    for i in range(startIdx, endIdx):
        f = swingFrames[i]
        sumAx += f['ax']
        sumAy += f['ay']
        sumAz += f['az']
        count += 1

    if count == 0:
        return {'dropScore': 0, 'dropAngleDeg': 90}

    meanAx = sumAx / count
    meanAy = sumAy / count
    meanAz = sumAz / count
    mag = math.sqrt(meanAx**2 + meanAy**2 + meanAz**2)

    print(f"    [DropAnalysis] window=[{startIdx}:{endIdx}], count={count}, "
          f"mean_ax={meanAx:.3f}, mean_ay={meanAy:.3f}, mean_az={meanAz:.3f}, mag={mag:.3f}")

    if mag < 0.1:
        print(f"    [DropAnalysis] magnitude {mag:.3f} < 0.1, returning default")
        return {'dropScore': 0, 'dropAngleDeg': 90}

    ratio = abs(meanAx) / mag
    angle = math.acos(min(1, ratio)) * 180 / math.pi

    return {
        'dropScore': round(ratio * 100),
        'dropAngleDeg': round(angle)
    }


if __name__ == '__main__':
    test_dir = os.path.join(os.path.dirname(__file__), '..', 'test data')
    files = [
        'rawdata_20260402_175251.csv',
        'rawdata_20260402_175341.csv',
    ]
    for fn in files:
        fp = os.path.join(test_dir, fn)
        if not os.path.exists(fp):
            print(f"SKIP: {fn} not found")
            continue
        print(f"\n{'='*60}")
        print(f"FILE: {fn}")
        print(f"{'='*60}")
        raw = load_raw(fp)
        print(f"Total frames: {len(raw)}, duration: {raw[-1]['t']-raw[0]['t']}ms")
        hits = simulate(raw)
        print(f"\nSummary: {len(hits)} hits")
        for i, h in enumerate(hits):
            print(f"  Hit {i+1}: speed={h['speed_kmh']} km/h, dropScore={h['dropScore']}%, "
                  f"angle={h['dropAngleDeg']}°, preCount={h['preBufferCount']}")
