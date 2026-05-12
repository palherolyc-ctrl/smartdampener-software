const config = require('./config')

// 状态机状态
const STATE = {
  IDLE: 'IDLE',
  SWING: 'SWING',
  HIT: 'HIT',
  COOLDOWN: 'COOLDOWN'
}

class HitDetector {
  constructor(options = {}) {
    this.radius = options.radius || config.DEFAULT_RADIUS
    this.swingStartThreshold = options.swingStartThreshold || config.SWING_START_THRESHOLD
    this.peakDropRatio = options.peakDropRatio || config.PEAK_DROP_RATIO
    this.swingTimeout = options.swingTimeout || config.SWING_TIMEOUT
    this.cooldownDuration = options.cooldownDuration || config.COOLDOWN_DURATION
    this.minOutputSpeedKmh = options.minOutputSpeedKmh || config.MIN_OUTPUT_SPEED_KMH

    // v1.1 预缓冲参数
    this.preBufferSize = Math.ceil(config.PRE_BUFFER_DURATION / config.SAMPLE_PERIOD)
    this.postHitFrames = Math.ceil(config.POST_HIT_DURATION / config.SAMPLE_PERIOD)

    // v1.1.1 滤波与峰值确认参数
    this.medianWindowSize = options.medianWindowSize || 3
    this.peakConfirmFrames = options.peakConfirmFrames || 3

    this.reset()
  }

  reset() {
    this.state = STATE.IDLE
    this.peakOmega = 0
    this.peakOmegaY = 0
    this.peakOmegaZ = 0
    this.peakTime = 0
    this.swingStartTime = 0
    this.cooldownStartTime = 0
    this.onHitCallback = null

    // v1.1 预缓冲环形队列
    this._preBuffer = []
    // v1.1 挥拍阶段帧记录
    this._swingFrames = []
    // v1.1 击球后续录
    this._postHitFrames = []
    this._postHitRemaining = 0
    // v1.1 挥拍能量累加
    this._sumWx2 = 0
    this._sumTotal2 = 0
    this._peakAbsWx = 0
    // v1.1 挂起的击球数据，等待续录完成后触发回调
    this._pendingHit = null
    // v1.1.1 中位数滤波窗口
    this._omegaWindow = []
    // v1.1.1 峰值确认计数器
    this._dropConfirmCount = 0
    // v1.2 预缓冲帧数（IDLE→SWING 时记录）
    this._preBufferCount = 0
  }

  updateRadius(r) {
    this.radius = r
  }

  onHit(callback) {
    this.onHitCallback = callback
  }

  /**
   * 处理一帧物理量数据
   * @param {Object} physical - convertToPhysical 的输出
   * @param {number} timestamp - 当前时间戳 (ms)
   * @param {boolean} saturated - 陀螺仪是否饱和
   */
  processFrame(physical, timestamp, saturated) {
    const omegaX = physical.omega_x
    const omegaY = physical.omega_y
    const omegaZ = physical.omega_z

    const frameData = {
      dt: 0,
      wx: Math.round(omegaX * 100) / 100,
      wy: Math.round(omegaY * 100) / 100,
      wz: Math.round(omegaZ * 100) / 100,
      ax: Math.round(physical.accel_x_g * 100) / 100,
      ay: Math.round(physical.accel_y_g * 100) / 100,
      az: Math.round(physical.accel_z_g * 100) / 100,
      timestamp: timestamp
    }

    const omegaYZ = Math.sqrt(omegaY * omegaY + omegaZ * omegaZ)

    // 击球后续录阶段
    if (this._postHitRemaining > 0) {
      this._postHitFrames.push(frameData)
      this._postHitRemaining--
      if (this._postHitRemaining === 0) {
        this._finalizeHit()
      }
      // 同时处理 COOLDOWN 状态
      if (this.state === STATE.COOLDOWN) {
        this._handleCooldown(timestamp)
      }
      return
    }

    switch (this.state) {
      case STATE.IDLE:
        this._pushPreBuffer(frameData)
        this._handleIdle(omegaYZ, omegaY, omegaZ, timestamp)
        break
      case STATE.SWING:
        this._swingFrames.push(frameData)
        this._accumulateEnergy(omegaX, omegaY, omegaZ)
        this._handleSwing(omegaYZ, omegaY, omegaZ, timestamp, saturated, omegaX)
        break
      case STATE.HIT:
        break
      case STATE.COOLDOWN:
        this._handleCooldown(timestamp)
        break
    }
  }

  /** 预缓冲：环形队列，始终保持最近 preBufferSize 帧 */
  _pushPreBuffer(frame) {
    this._preBuffer.push(frame)
    if (this._preBuffer.length > this.preBufferSize) {
      this._preBuffer.shift()
    }
  }

  /** 累加挥拍能量（用于长轴旋转占比计算） */
  _accumulateEnergy(wx, wy, wz) {
    const wx2 = wx * wx
    this._sumWx2 += wx2
    this._sumTotal2 += wx2 + wy * wy + wz * wz
    const absWx = Math.abs(wx)
    if (absWx > this._peakAbsWx) {
      this._peakAbsWx = absWx
    }
  }

  /** v1.1.1 中位数滤波：返回滑动窗口中位数 */
  _medianFilter(omegaYZ) {
    this._omegaWindow.push(omegaYZ)
    if (this._omegaWindow.length > this.medianWindowSize) {
      this._omegaWindow.shift()
    }
    const sorted = this._omegaWindow.slice().sort((a, b) => a - b)
    return sorted[Math.floor(sorted.length / 2)]
  }

  _handleIdle(omegaYZ, omegaY, omegaZ, timestamp) {
    // 滤波（IDLE 阶段也更新窗口以保持连续性）
    this._medianFilter(omegaYZ)

    if (omegaYZ >= this.swingStartThreshold) {
      this.state = STATE.SWING
      this.swingStartTime = timestamp
      this.peakOmega = omegaYZ
      this.peakOmegaY = omegaY
      this.peakOmegaZ = omegaZ
      this.peakTime = timestamp
      this._dropConfirmCount = 0

      // 将预缓冲内容复制到挥拍帧中
      this._swingFrames = this._preBuffer.slice()
      this._preBufferCount = this._swingFrames.length
      // 重置能量累加器
      this._sumWx2 = 0
      this._sumTotal2 = 0
      this._peakAbsWx = 0
      // 对预缓冲帧也累加能量
      for (const f of this._swingFrames) {
        this._accumulateEnergy(f.wx, f.wy, f.wz)
      }

      console.log(`[Algorithm] IDLE→SWING, ω=${omegaYZ.toFixed(1)} rad/s`)
    }
  }

  _handleSwing(omegaYZ, omegaY, omegaZ, timestamp, saturated, omegaX) {
    // 超时检查
    if (timestamp - this.swingStartTime > this.swingTimeout) {
      console.log(`[Algorithm] SWING→IDLE (超时), peak=${this.peakOmega.toFixed(1)}`)
      this.state = STATE.IDLE
      this._swingFrames = []
      this._dropConfirmCount = 0
      return
    }

    // v1.1.1 中位数滤波后的角速度用于峰值检测
    const smoothedOmega = this._medianFilter(omegaYZ)

    // 更新峰值（使用滤波值）
    if (smoothedOmega > this.peakOmega) {
      this.peakOmega = smoothedOmega
      this.peakOmegaY = omegaY
      this.peakOmegaZ = omegaZ
      this.peakTime = timestamp
      this._dropConfirmCount = 0
      return
    }

    // v1.1.1 峰值下降确认：需要连续 N 帧保持下降才触发
    const dropRatio = (this.peakOmega - smoothedOmega) / this.peakOmega
    if (dropRatio >= this.peakDropRatio) {
      this._dropConfirmCount++
      if (this._dropConfirmCount < this.peakConfirmFrames) {
        return
      }
    } else {
      this._dropConfirmCount = 0
      return
    }

    if (this._dropConfirmCount >= this.peakConfirmFrames) {
      // 计算速度
      const speedMs = this.radius * this.peakOmega
      const speedKmh = speedMs * config.MS_TO_KMH
      const speedMph = speedMs * config.MS_TO_MPH

      // 最低速度过滤
      if (speedKmh < this.minOutputSpeedKmh) {
        console.log(`[Algorithm] SWING→IDLE (速度${speedKmh.toFixed(1)}km/h < ${this.minOutputSpeedKmh}km/h)`)
        this.state = STATE.IDLE
        this._swingFrames = []
        return
      }

      console.log(`[Algorithm] SWING→COOLDOWN 击球! peak=${this.peakOmega.toFixed(1)} rad/s, speed=${speedKmh.toFixed(1)} km/h, confirm=${this._dropConfirmCount}`)

      // v1.1 长轴旋转分析
      const axialResult = this._analyzeAxialRotation()
      // v1.2 掉拍头分析（重力投影比）
      const dropResult = this._analyzeRacketDrop()

      // 准备挂起（等续录完成）
      this._pendingHit = {
        speed_ms: Math.round(speedMs * 100) / 100,
        speed_kmh: Math.round(speedKmh * 10) / 10,
        speed_mph: Math.round(speedMph * 10) / 10,
        omega_y: Math.round(this.peakOmegaY * 100) / 100,
        omega_z: Math.round(this.peakOmegaZ * 100) / 100,
        omega_total: Math.round(this.peakOmega * 100) / 100,
        timestamp: this.peakTime,
        saturated: saturated,
        // v1.1 长轴旋转
        axialRotationRatio: axialResult.axialRotationRatio,
        peakAxialRotation: axialResult.peakAxialRotation,
        // v1.2 掉拍头
        dropScore: dropResult.dropScore,
        dropAngleDeg: dropResult.dropAngleDeg
      }

      // 进入 COOLDOWN 并开始后续录
      this.state = STATE.COOLDOWN
      this.cooldownStartTime = timestamp
      this._postHitFrames = []
      this._postHitRemaining = this.postHitFrames
    }
  }

  /**
   * v1.1 长轴旋转分析：计算 ωx 能量占比
   */
  _analyzeAxialRotation() {
    if (this._sumTotal2 === 0) {
      return { axialRotationRatio: 0, peakAxialRotation: 0 }
    }
    const ratio = (this._sumWx2 / this._sumTotal2) * 100
    return {
      axialRotationRatio: Math.round(ratio * 10) / 10,
      peakAxialRotation: Math.round(this._peakAbsWx * 100) / 100
    }
  }

  /**
   * v1.2 掉拍头分析：计算挥拍前静态窗口内 x 轴重力投影比
   * 物理原理：掉拍头后拍头朝下，x 轴（拍长轴）与重力方向对齐，
   * 此时 |ax| / |a_total| 接近 1；未掉拍头时 x 轴接近水平，比值较低。
   */
  _analyzeRacketDrop() {
    const preCount = this._preBufferCount
    if (preCount < 3) {
      return { dropScore: 0, dropAngleDeg: 90 }
    }

    // 取预缓冲末尾的静态窗口（距挥拍起点最近的低速帧）
    const staticWindowFrames = Math.ceil(config.DROP_STATIC_WINDOW / config.SAMPLE_PERIOD)
    const startIdx = Math.max(0, preCount - staticWindowFrames)
    const endIdx = preCount

    let sumAx = 0, sumAy = 0, sumAz = 0
    let count = 0

    for (let i = startIdx; i < endIdx; i++) {
      const f = this._swingFrames[i]
      sumAx += f.ax
      sumAy += f.ay
      sumAz += f.az
      count++
    }

    if (count === 0) {
      return { dropScore: 0, dropAngleDeg: 90 }
    }

    const meanAx = sumAx / count
    const meanAy = sumAy / count
    const meanAz = sumAz / count
    const magnitude = Math.sqrt(meanAx * meanAx + meanAy * meanAy + meanAz * meanAz)

    if (magnitude < 0.1) {
      return { dropScore: 0, dropAngleDeg: 90 }
    }

    const ratio = Math.abs(meanAx) / magnitude
    const angleDeg = Math.acos(Math.min(1, ratio)) * 180 / Math.PI

    console.log(`[Algorithm] DropScore=${(ratio * 100).toFixed(1)}%, angle=${angleDeg.toFixed(1)}°, window=${count} frames`)

    return {
      dropScore: Math.round(ratio * 100),    // 0-100%
      dropAngleDeg: Math.round(angleDeg)      // 0-90°
    }
  }

  /**
   * v1.1 续录完成后，构建波形并触发回调
   */
  _finalizeHit() {
    if (!this._pendingHit) return

    // 构建完整波形
    const allFrames = this._swingFrames.concat(this._postHitFrames)
    const hitTime = this._pendingHit.timestamp

    // 计算 startOffset（第一帧相对于击球时刻的偏移）
    const startOffset = allFrames.length > 0
      ? allFrames[0].timestamp - hitTime
      : -config.PRE_BUFFER_DURATION

    const waveform = {
      sampleRate: Math.round(1000 / config.SAMPLE_PERIOD),
      startOffset: Math.round(startOffset),
      samples: allFrames.map((f, i) => ({
        dt: i === 0 ? 0 : f.timestamp - allFrames[0].timestamp,
        wx: f.wx,
        wy: f.wy,
        wz: f.wz,
        ax: f.ax,
        ay: f.ay,
        az: f.az
      }))
    }

    this._pendingHit.waveform = waveform

    // 触发回调
    if (this.onHitCallback) {
      this.onHitCallback(this._pendingHit)
    }

    // 清理
    this._pendingHit = null
    this._swingFrames = []
    this._postHitFrames = []
  }

  _handleCooldown(timestamp) {
    if (timestamp - this.cooldownStartTime >= this.cooldownDuration) {
      console.log('[Algorithm] COOLDOWN→IDLE')
      this.state = STATE.IDLE
    }
  }

  getState() {
    return this.state
  }
}

module.exports = {
  HitDetector,
  STATE
}
