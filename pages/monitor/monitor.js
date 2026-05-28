const { getBLEManager } = require('../../utils/ble')
const { HitDetector } = require('../../utils/algorithm')
const protocol = require('../../utils/protocol')
const storage = require('../../utils/storage')
const config = require('../../utils/config')

const app = getApp()

// 语音播报 - 音频素材拼接播放
const AUDIO_BASE = '/audio/'
// 创建音频上下文池，减少加载等待
const AUDIO_POOL_SIZE = 2
const audioPool = []
for (let i = 0; i < AUDIO_POOL_SIZE; i++) {
  const ctx = wx.createInnerAudioContext()
  ctx.volume = 1.0
  audioPool.push(ctx)
}

const COACH_AUDIO_FILES = {
  frameUp: 'coach_frame_up.wav',
  relaxGrip: 'coach_relax_grip.wav',
  upwardForce: 'coach_upward_force.wav'
}

Page({
  data: {
    connected: false,
    deviceName: '',
    practicing: false,
    practiceTime: '0:00',
    displaySpeed: 0,
    unit: 'kmh',
    maxSpeed: 0,
    avgSpeed: 0,
    hitCount: 0,
    speedVoiceEnabled: true,
    coachVoiceEnabled: true,
    speedAnimating: false,
    saturatedWarning: false,
    motionFeedback: [],
    coachSuggestionText: '',
    coachSuggestionReason: '',
    coachSuggestionCls: 'neutral',

  },

  onLoad() {
    this.bleManager = getBLEManager()
    this.hitDetector = null
    this.currentSession = null
    this.practiceTimer = null
    this.practiceStartTime = 0
    this.rawDataBuffer = []
    this.frameCount = 0
    this.coachHistory = []
    this._handleBLEData = this._handleBLEData.bind(this)
  },

  onShow() {
    this.bleManager.onData(this._handleBLEData)
    const settings = app.globalData.settings
    this.setData({
      connected: app.globalData.bleConnected,
      deviceName: app.globalData.deviceName || '',
      unit: settings.unit,
      speedVoiceEnabled: settings.speedVoiceEnabled !== false,
      coachVoiceEnabled: settings.coachVoiceEnabled !== false
    })

    // 监听连接状态变化
    this._unsubscribeState = this.bleManager.onStateChange((state) => {
      if (state === 'disconnected') {
        this.setData({ connected: false })
        if (this.data.practicing) {
          this._endPractice()
          wx.showToast({ title: '设备断开，练习已结束', icon: 'none' })
        }
      } else if (state === 'connected') {
        this.setData({
          connected: true,
          deviceName: app.globalData.deviceName
        })
      }
    })
  },

  onHide() {
    if (!this.data.practicing) {
      this.bleManager.onData(null)
    }
  },

  onUnload() {
    if (this._unsubscribeState) this._unsubscribeState()
    if (!this.data.practicing) {
      this.bleManager.onData(null)
    }
  },

  _handleBLEData(rawFrame) {
    if (!this.data.practicing) return
    this._processFrame(rawFrame)
  },

  toggleUnit() {
    const newUnit = this.data.unit === 'kmh' ? 'mph' : 'kmh'
    app.globalData.settings.unit = newUnit
    app.saveSettings()

    // 转换已显示的数据
    const convertSpeed = (speed) => {
      if (speed <= 0) return 0
      if (newUnit === 'mph') {
        return Math.round(speed / config.MS_TO_KMH * config.MS_TO_MPH * 10) / 10
      } else {
        return Math.round(speed / config.MS_TO_MPH * config.MS_TO_KMH * 10) / 10
      }
    }

    this.setData({
      unit: newUnit,
      displaySpeed: convertSpeed(this.data.displaySpeed),
      maxSpeed: convertSpeed(this.data.maxSpeed),
      avgSpeed: convertSpeed(this.data.avgSpeed)
    })
  },

  toggleSpeedVoice(e) {
    const enabled = e.detail.value
    this.setData({ speedVoiceEnabled: enabled })
    app.globalData.settings.speedVoiceEnabled = enabled
    app.globalData.settings.voiceEnabled = app.globalData.settings.speedVoiceEnabled || app.globalData.settings.coachVoiceEnabled
    app.saveSettings()
  },

  toggleCoachVoice(e) {
    const enabled = e.detail.value
    this.setData({ coachVoiceEnabled: enabled })
    app.globalData.settings.coachVoiceEnabled = enabled
    app.globalData.settings.voiceEnabled = app.globalData.settings.speedVoiceEnabled || app.globalData.settings.coachVoiceEnabled
    app.saveSettings()
  },

  startPractice() {
    if (!this.data.connected) {
      wx.showToast({ title: '请先连接设备', icon: 'none' })
      return
    }

    // 创建新会话
    this.currentSession = storage.createSession()
    this.frameCount = 0
    this.rawDataBuffer = []
    this.coachHistory = []

    // 创建击球检测器
    const settings = app.globalData.settings
    this.hitDetector = new HitDetector({ radius: settings.radius })
    this.hitDetector.onHit((hitData) => {
      try {
        this._onHitDetected(hitData)
      } catch (e) {
        console.error('[Monitor] _onHitDetected 异常:', e)
      }
    })

    // 数据回调已由页面生命周期统一注册，训练开始时不再动态修改回调函数

    // 开始计时
    this.practiceStartTime = Date.now()
    this.practiceTimer = setInterval(() => {
      const elapsed = Math.floor((Date.now() - this.practiceStartTime) / 1000)
      this.setData({ practiceTime: storage.formatDuration(elapsed) })
    }, 1000)

    this.setData({
      practicing: true,
      displaySpeed: 0,
      maxSpeed: 0,
      avgSpeed: 0,
      hitCount: 0,
      saturatedWarning: false,
      motionFeedback: [],
      coachSuggestionText: '',
      coachSuggestionReason: '',
      coachSuggestionCls: 'neutral'
    })

    console.log('[Monitor] 练习已开始, hitDetector:', !!this.hitDetector, ', bleManager.connected:', this.bleManager.connected)
    wx.showToast({ title: '练习开始', icon: 'success' })
  },

  endPractice() {
    wx.showModal({
      title: '结束练习',
      content: `本次共检测 ${this.data.hitCount} 次击球，确认结束？`,
      success: (res) => {
        if (res.confirm) {
          this._endPractice()
        }
      }
    })
  },

  _endPractice() {
    // 停止计时
    if (this.practiceTimer) {
      clearInterval(this.practiceTimer)
      this.practiceTimer = null
    }

    // 保存会话
    if (this.currentSession && this.currentSession.hits.length > 0) {
      storage.saveSession(this.currentSession)
      wx.showToast({ title: '练习已保存', icon: 'success' })
    }

    // 保存残余原始数据
    if (app.globalData.settings.rawDataEnabled && this.rawDataBuffer.length > 0 && this.currentSession) {
      storage.saveRawData(this.currentSession.sessionId, this.rawDataBuffer)
      this.rawDataBuffer = []
    }

    // 清除回调
    this.bleManager.onData(null)
    this.hitDetector = null
    this.currentSession = null

    this.setData({ practicing: false, motionFeedbackVisible: false })
  },

  _processFrame(rawFrame) {
    const timestamp = Date.now()
    this.frameCount++

    // 诊断日志：前 3 帧 + 每 100 帧
    if (this.frameCount <= 3 || this.frameCount % 100 === 0) {
      const state = this.hitDetector ? this.hitDetector.getState() : 'NO_DETECTOR'
      console.log(`[Monitor] 帧#${this.frameCount}, 击球: ${this.data.hitCount}, 状态: ${state}, gx=${rawFrame.gx} gy=${rawFrame.gy} gz=${rawFrame.gz}`)
    }

    // 原始数据记录
    if (app.globalData.settings.rawDataEnabled && this.currentSession) {
      this.rawDataBuffer.push({
        t: timestamp - this.practiceStartTime,
        gx: rawFrame.gx,
        gy: rawFrame.gy,
        gz: rawFrame.gz,
        ax: rawFrame.ax,
        ay: rawFrame.ay,
        az: rawFrame.az
      })

      // 每 500 帧批量保存一次 (~8 秒的数据)
      if (this.rawDataBuffer.length >= 500) {
        storage.saveRawData(this.currentSession.sessionId, this.rawDataBuffer)
        this.rawDataBuffer = []
      }
    }

    // 转换为物理量
    const physical = protocol.convertToPhysical(rawFrame)
    const saturated = protocol.isGyroSaturated(rawFrame)

    // 送入击球检测器
    if (this.hitDetector) {
      this.hitDetector.processFrame(physical, timestamp, saturated)
    }
  },

  _onHitDetected(hitData) {
    const unit = this.data.unit
    const speed = unit === 'kmh' ? hitData.speed_kmh : hitData.speed_mph
    const hitCount = this.data.hitCount + 1
    const coachSuggestion = this._generateCoachSuggestion(hitData)

    // 更新会话数据
    if (this.currentSession) {
      this.currentSession.hits.push({
        index: hitCount,
        timestamp: new Date(hitData.timestamp).toISOString(),
        speed_kmh: hitData.speed_kmh,
        speed_mph: hitData.speed_mph,
        omega_y: hitData.omega_y,
        omega_z: hitData.omega_z,
        omega_total: hitData.omega_total,
        saturated: hitData.saturated,
        // v1.1 新增
        axialRotationRatio: hitData.axialRotationRatio,
        peakAxialRotation: hitData.peakAxialRotation,
        coachSuggestion: coachSuggestion.text,
        coachReason: coachSuggestion.reason,
        waveform: hitData.waveform
      })
    }

    // 计算统计数据
    const allSpeeds = this.currentSession ?
      this.currentSession.hits.map(h => unit === 'kmh' ? h.speed_kmh : h.speed_mph) : [speed]
    const maxSpeed = Math.max(...allSpeeds)
    const avgSpeed = Math.round(allSpeeds.reduce((a, b) => a + b, 0) / allSpeeds.length * 10) / 10

    // 速度动画
    this.setData({
      displaySpeed: speed,
      hitCount: hitCount,
      maxSpeed: maxSpeed,
      avgSpeed: avgSpeed,
      speedAnimating: true,
      saturatedWarning: hitData.saturated,
      // v1.2 动作反馈
      motionFeedback: this._generateMotionFeedback(hitData),
      coachSuggestionText: coachSuggestion.text,
      coachSuggestionReason: coachSuggestion.reason,
      coachSuggestionCls: coachSuggestion.cls
    })

    this._recordCoachHistory(hitData, coachSuggestion)

    setTimeout(() => {
      this.setData({ speedAnimating: false })
    }, 200)

    this._speakHitFeedback(speed, unit, coachSuggestion)
  },

  /**
   * v1.2 生成动作反馈文字
   */
  _generateMotionFeedback(hitData) {
    const parts = []

    // 内旋评价
    const ar = hitData.axialRotationRatio || 0
    if (ar >= config.AXIAL_ROTATION_GOOD) {
      parts.push({ label: '内旋', value: ar + '%', cls: 'good' })
    } else if (ar >= config.AXIAL_ROTATION_FAIR) {
      parts.push({ label: '内旋', value: ar + '%', cls: 'fair' })
    } else {
      parts.push({ label: '内旋', value: ar + '%', cls: 'weak' })
    }

    return parts
  },

  _generateCoachSuggestion(hitData) {
    const ratio = hitData.axialRotationRatio || 0
    const omega = hitData.omega_total || 0
    const speed = hitData.speed_kmh || 0

    if (hitData.saturated) {
      return {
        code: 'relaxGrip',
        text: '松握拍',
        reason: '传感器接近饱和，先把手臂放松',
        cls: 'relax'
      }
    }

    if (this._isRecentAxialUnstable()) {
      return {
        code: 'relaxGrip',
        text: '松握拍',
        reason: '最近3拍内旋波动较大，先稳定释放',
        cls: 'relax'
      }
    }

    if (omega < config.COACH_MIN_OMEGA_TOTAL || speed < config.COACH_MIN_SPEED_KMH) {
      return {
        code: 'upwardForce',
        text: '向上发力',
        reason: `挥拍强度偏低，速度 ${Math.round(speed)} km/h`,
        cls: 'upward'
      }
    }

    if (ratio < config.COACH_MIN_AXIAL_RATIO) {
      return {
        code: 'frameUp',
        text: '拍框先上',
        reason: `内旋参与 ${Math.round(ratio)}%，避免拍面开早`,
        cls: 'frame'
      }
    }

    return {
      code: 'frameUp',
      text: '拍框先上',
      reason: `内旋参与 ${Math.round(ratio)}%，继续保持拍框领先`,
      cls: 'frame'
    }
  },

  _isRecentAxialUnstable() {
    const historySize = config.COACH_HISTORY_SIZE || 3
    if (!this.coachHistory || this.coachHistory.length < historySize) return false

    const recent = this.coachHistory.slice(-historySize)
    const ratios = recent.map(h => h.axialRotationRatio || 0)
    const range = Math.max(...ratios) - Math.min(...ratios)
    return range >= config.COACH_UNSTABLE_RATIO_RANGE
  },

  _recordCoachHistory(hitData, coachSuggestion) {
    if (!this.coachHistory) this.coachHistory = []
    this.coachHistory.push({
      axialRotationRatio: hitData.axialRotationRatio || 0,
      omega_total: hitData.omega_total || 0,
      speed_kmh: hitData.speed_kmh || 0,
      saturated: !!hitData.saturated,
      suggestion: coachSuggestion.text
    })

    const keep = (config.COACH_HISTORY_SIZE || 3) + 2
    if (this.coachHistory.length > keep) {
      this.coachHistory = this.coachHistory.slice(-keep)
    }
  },




  /**
   * 将数字拆解为音频文件序列
   * 例: 156 → ['1', 'bai', '5', 'shi', '6']
   * 例: 80  → ['8', 'shi']
   * 例: 203 → ['2', 'bai', '0', '3']
   */
  _numberToAudioKeys(num) {
    if (num === 0) return ['0']

    const keys = []
    const bai = Math.floor(num / 100)
    const shi = Math.floor((num % 100) / 10)
    const ge = num % 10

    if (bai > 0) {
      keys.push(String(bai), 'bai')
    }

    if (shi > 0) {
      keys.push(String(shi), 'shi')
    } else if (bai > 0 && ge > 0) {
      keys.push('0') // 百零X
    }

    if (ge > 0) {
      keys.push(String(ge))
    }

    return keys
  },

  /**
   * 按顺序播放音频文件列表（双缓冲减少间隔）
   */
  _playAudioSequence(keys, index, onDone) {
    if (index >= keys.length) {
      if (onDone) onDone()
      return
    }

    const ctxIndex = index % AUDIO_POOL_SIZE
    const ctx = audioPool[ctxIndex]

    // 清除旧回调
    ctx.offEnded()
    ctx.offError()

    ctx.src = `${AUDIO_BASE}${keys[index]}.mp3`

    // 预加载下一个
    if (index + 1 < keys.length) {
      const nextCtx = audioPool[(index + 1) % AUDIO_POOL_SIZE]
      nextCtx.src = `${AUDIO_BASE}${keys[index + 1]}.mp3`
    }

    ctx.onEnded(() => {
      ctx.offEnded()
      ctx.offError()
      this._playAudioSequence(keys, index + 1, onDone)
    })

    ctx.onError((err) => {
      ctx.offEnded()
      ctx.offError()
      console.warn(`[Voice] 播放 ${keys[index]}.mp3 失败:`, err)
      this._playAudioSequence(keys, index + 1, onDone)
    })

    ctx.play()
  },

  _playAudioFile(file, onDone) {
    const ctx = audioPool[0]
    ctx.offEnded()
    ctx.offError()
    ctx.src = `${AUDIO_BASE}${file}`

    ctx.onEnded(() => {
      ctx.offEnded()
      ctx.offError()
      if (onDone) onDone()
    })

    ctx.onError((err) => {
      ctx.offEnded()
      ctx.offError()
      console.warn(`[Voice] 播放 ${file} 失败:`, err)
      if (onDone) onDone()
    })

    ctx.play()
  },

  _playVoiceQueue(items) {
    audioPool.forEach(ctx => {
      ctx.stop()
      ctx.offEnded()
      ctx.offError()
    })

    if (!items || items.length === 0) return

    const queue = items.slice()
    const playNext = () => {
      const item = queue.shift()
      if (!item) return

      const done = () => {
        setTimeout(playNext, 120)
      }

      if (item.type === 'sequence') {
        this._playAudioSequence(item.keys, 0, done)
      } else if (item.type === 'file') {
        this._playAudioFile(item.file, done)
      } else {
        done()
      }
    }

    playNext()
  },

  _speakHitFeedback(speed, unit, coachSuggestion) {
    const items = []

    if (this.data.speedVoiceEnabled) {
      const roundedSpeed = Math.round(speed)
      const keys = this._numberToAudioKeys(roundedSpeed)
      keys.push(unit === 'kmh' ? 'kmh' : 'mph')
      items.push({ type: 'sequence', keys })
      console.log(`[Voice] 速度播报 ${roundedSpeed} → [${keys.join(', ')}]`)
    }

    if (this.data.coachVoiceEnabled && coachSuggestion && coachSuggestion.code) {
      const file = COACH_AUDIO_FILES[coachSuggestion.code]
      if (file) {
        items.push({ type: 'file', file })
        console.log(`[CoachVoice] 教练口令: ${coachSuggestion.text}`)
      }
    }

    this._playVoiceQueue(items)
  },

  _speakSpeed(speed, unit) {
    try {
      const roundedSpeed = Math.round(speed)
      const keys = this._numberToAudioKeys(roundedSpeed)
      keys.push(unit === 'kmh' ? 'kmh' : 'mph')
      console.log(`[Voice] 播报 ${roundedSpeed} → [${keys.join(', ')}]`)

      this._playVoiceQueue([{ type: 'sequence', keys }])
    } catch (e) {
      console.log('语音播报异常:', e)
    }
  },

  _speakCoachSuggestion(suggestion) {
    if (!suggestion || !suggestion.code) return

    try {
      const file = COACH_AUDIO_FILES[suggestion.code]
      if (!file) return

      console.log(`[CoachVoice] 播报: ${suggestion.text}`)
      this._playVoiceQueue([{ type: 'file', file }])
    } catch (e) {
      console.log('教练语音播报异常:', e)
    }
  },

  _numberToChinese(num) {
    const digits = ['零', '一', '二', '三', '四', '五', '六', '七', '八', '九']
    const units = ['', '十', '百', '千']

    if (num === 0) return '零'

    let result = ''
    const str = String(num)
    const len = str.length

    for (let i = 0; i < len; i++) {
      const digit = parseInt(str[i])
      const unitIndex = len - 1 - i

      if (digit === 0) {
        if (result && !result.endsWith('零') && i < len - 1) {
          result += '零'
        }
      } else {
        // 特殊处理：十位是1时省略"一"
        if (unitIndex === 1 && digit === 1 && i === 0) {
          result += units[unitIndex]
        } else {
          result += digits[digit] + units[unitIndex]
        }
      }
    }

    // 去掉末尾的零
    result = result.replace(/零+$/, '')
    return result
  }
})
