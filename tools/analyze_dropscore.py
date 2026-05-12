"""Analyze DropScore results from both app output and raw data simulation"""
import csv, math, os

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
DROP_STATIC_WINDOW = 200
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
        ox = raw['gx'] * GYRO_SENSITIVITY * DEG_TO_RAD
        oy = raw['gy'] * GYRO_SENSITIVITY * DEG_TO_RAD
        oz = raw['gz'] * GYRO_SENSITIVITY * DEG_TO_RAD
        ax = round(raw['ax'] * ACCEL_SENSITIVITY, 2)
        ay = round(raw['ay'] * ACCEL_SENSITIVITY, 2)
        az = round(raw['az'] * ACCEL_SENSITIVITY, 2)
        fd = {'wx':round(ox,2),'wy':round(oy,2),'wz':round(oz,2),'ax':ax,'ay':ay,'az':az,'timestamp':t}
        oyz = math.sqrt(oy**2 + oz**2)

        if postHitRemaining > 0:
            postHitRemaining -= 1
            if state=='COOLDOWN' and t-cooldownStartTime>=COOLDOWN_DURATION: state='IDLE'
            continue

        if state == 'IDLE':
            preBuffer.append(fd)
            if len(preBuffer) > preBufferSize: preBuffer.pop(0)
            mf(oyz)
            if oyz >= SWING_START_THRESHOLD:
                state='SWING'; swingStartTime=t; peakOmega=oyz; peakOmegaY=oy; peakOmegaZ=oz; peakTime=t
                dropConfirmCount=0; swingFrames=list(preBuffer); preBufferCount=len(swingFrames)
        elif state == 'SWING':
            swingFrames.append(fd)
            if t-swingStartTime > SWING_TIMEOUT:
                state='IDLE'; swingFrames=[]; dropConfirmCount=0; continue
            sm = mf(oyz)
            if sm > peakOmega:
                peakOmega=sm; peakOmegaY=oy; peakOmegaZ=oz; peakTime=t; dropConfirmCount=0; continue
            dr = (peakOmega-sm)/peakOmega if peakOmega>0 else 0
            if dr >= PEAK_DROP_RATIO:
                dropConfirmCount += 1
                if dropConfirmCount < 3: continue
            else:
                dropConfirmCount=0; continue
            if dropConfirmCount >= 3:
                sMs = DEFAULT_RADIUS*peakOmega; sKmh = sMs*3.6
                if sKmh < MIN_OUTPUT_SPEED_KMH: state='IDLE'; swingFrames=[]; continue
                ds = analyze_drop(swingFrames, preBufferCount)
                hits.append({'speed_kmh':round(sKmh,1), 'dropScore':ds['dropScore'], 'dropAngleDeg':ds['dropAngleDeg'],
                             'preCount':preBufferCount, 'mean_ax':ds.get('mean_ax',0), 'mean_ay':ds.get('mean_ay',0), 'mean_az':ds.get('mean_az',0)})
                state='COOLDOWN'; cooldownStartTime=t; postHitRemaining=postHitFrames_count
        elif state == 'COOLDOWN':
            if t-cooldownStartTime>=COOLDOWN_DURATION: state='IDLE'
    return hits

def analyze_drop(sf, pc):
    if pc < 3: return {'dropScore':0,'dropAngleDeg':90}
    swf = math.ceil(DROP_STATIC_WINDOW / SAMPLE_PERIOD)
    si = max(0, pc-swf); ei = pc
    sx=sy=sz=c=0
    for i in range(si,ei):
        f=sf[i]; sx+=f['ax']; sy+=f['ay']; sz+=f['az']; c+=1
    if c==0: return {'dropScore':0,'dropAngleDeg':90}
    mx=sx/c; my=sy/c; mz=sz/c
    mag = math.sqrt(mx*mx+my*my+mz*mz)
    if mag<0.1: return {'dropScore':0,'dropAngleDeg':90}
    r = abs(mx)/mag
    a = math.acos(min(1,r))*180/math.pi
    return {'dropScore':round(r*100),'dropAngleDeg':round(a),'mean_ax':round(mx,3),'mean_ay':round(my,3),'mean_az':round(mz,3)}

if __name__ == '__main__':
    td = os.path.join(os.path.dirname(__file__), '..', 'test data')
    
    groups = [
        ('有掉拍头 (11拍)', 'rawdata_20260405_140831.csv', 'practice_20260405_140831.csv'),
        ('无掉拍头 (10拍)', 'rawdata_20260405_140943.csv', 'practice_20260405_140943.csv'),
    ]
    
    for label, raw_fn, prac_fn in groups:
        print(f"\n{'='*70}")
        print(f"  {label}")
        print(f"{'='*70}")
        
        # Load app results
        prac_path = os.path.join(td, prac_fn)
        app_hits = []
        if os.path.exists(prac_path):
            with open(prac_path,'r') as f:
                for row in csv.DictReader(f):
                    app_hits.append({'speed':float(row['Speed_kmh']),
                                     'ds':int(row['DropScore']),'da':int(row['DropAngleDeg'])})
        
        # Simulate
        raw_path = os.path.join(td, raw_fn)
        sim_hits = simulate(load_raw(raw_path))
        
        print(f"\n  {'#':>3}  {'App速度':>7}  {'App掉拍':>7}  {'Sim掉拍':>7}  {'SimAx':>8}  {'SimAy':>8}  {'SimAz':>8}")
        print(f"  {'-'*3}  {'-'*7}  {'-'*7}  {'-'*7}  {'-'*8}  {'-'*8}  {'-'*8}")
        
        app_scores = []
        sim_scores = []
        for i in range(max(len(app_hits), len(sim_hits))):
            ah = app_hits[i] if i < len(app_hits) else None
            sh = sim_hits[i] if i < len(sim_hits) else None
            a_spd = f"{ah['speed']:.0f}" if ah else '--'
            a_ds = f"{ah['ds']}%" if ah else '--'
            s_ds = f"{sh['dropScore']}%" if sh else '--'
            s_ax = f"{sh['mean_ax']:.3f}" if sh else '--'
            s_ay = f"{sh['mean_ay']:.3f}" if sh else '--'
            s_az = f"{sh['mean_az']:.3f}" if sh else '--'
            print(f"  {i+1:>3}  {a_spd:>7}  {a_ds:>7}  {s_ds:>7}  {s_ax:>8}  {s_ay:>8}  {s_az:>8}")
            if ah: app_scores.append(ah['ds'])
            if sh: sim_scores.append(sh['dropScore'])
        
        if app_scores:
            print(f"\n  App DropScore: min={min(app_scores)}, max={max(app_scores)}, "
                  f"mean={sum(app_scores)/len(app_scores):.1f}")
        if sim_scores:
            print(f"  Sim DropScore: min={min(sim_scores)}, max={max(sim_scores)}, "
                  f"mean={sum(sim_scores)/len(sim_scores):.1f}")
    
    # Summary comparison
    print(f"\n{'='*70}")
    print(f"  分离度分析")
    print(f"{'='*70}")
    g1_app = []; g2_app = []
    for prac_fn, store in [('practice_20260405_140831.csv', g1_app), ('practice_20260405_140943.csv', g2_app)]:
        p = os.path.join(td, prac_fn)
        if os.path.exists(p):
            with open(p,'r') as f:
                for row in csv.DictReader(f): store.append(int(row['DropScore']))
    
    if g1_app and g2_app:
        print(f"\n  有掉拍头: range=[{min(g1_app)}, {max(g1_app)}], mean={sum(g1_app)/len(g1_app):.1f}")
        print(f"  无掉拍头: range=[{min(g2_app)}, {max(g2_app)}], mean={sum(g2_app)/len(g2_app):.1f}")
        overlap_lo = max(min(g1_app), min(g2_app))
        overlap_hi = min(max(g1_app), max(g2_app))
        if overlap_lo <= overlap_hi:
            g1_in = sum(1 for x in g1_app if overlap_lo <= x <= overlap_hi)
            g2_in = sum(1 for x in g2_app if overlap_lo <= x <= overlap_hi)
            print(f"  重叠区间: [{overlap_lo}, {overlap_hi}]")
            print(f"  有掉拍头在重叠区: {g1_in}/{len(g1_app)}")
            print(f"  无掉拍头在重叠区: {g2_in}/{len(g2_app)}")
        else:
            print(f"  无重叠，完全分离!")
