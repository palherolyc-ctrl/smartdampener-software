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
    voiceEnabled: true,
    speedAnimating: false,
    saturatedWarning: false,
    motionFeedback: [],
    reconnecting: false,

  },

  onLoad() {
    this.bleManager = getBLEManager()
    this.hitDetector = null
    this.currentSession = null
    this.practiceTimer = null
    this.reconnectTimer = null
    this.practiceStartTime = 0
    this.rawDataBuffer = []
    this.frameCount = 0
    this._handleBLEData = this._handleBLEData.bind(this)
  },

  onShow() {
    this.bleManager.onData(this._handleBLEData)
    const settings = app.globalData.settings
    this.setData({
      connected: app.globalData.bleConnected,
      deviceName: app.globalData.deviceName || '',
      unit: settings.unit,
      voiceEnabled: settings.voiceEnabled
    })

    // 监听连接状态变化
    if (this._unsubscribeState) this._unsubscribeState()
    this._unsubscribeState = this.bleManager.onStateChange((state) => {
      if (state === 'disconnected') {
        this.setData({ connected: false })
        app.globalData.bleConnected = false
        if (this.data.practicing) {
          this._handleTrainingDisconnect()
          return
        }
      } else if (state === 'connected') {
        this._clearReconnectTimer()
        this.bleManager.onData(this._handleBLEData)
        app.globalData.bleConnected = true
        app.globalData.deviceId = this.bleManager.deviceId
        this.setData({
          connected: true,
          reconnecting: false,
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
    this._clearReconnectTimer()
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

  toggleVoice(e) {
    const enabled = e.detail.value
    this.setData({ voiceEnabled: enabled })
    app.globalData.settings.voiceEnabled = enabled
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
      reconnecting: false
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

  _handleTrainingDisconnect() {
    this.setData({ connected: false, reconnecting: true })
    if (this.reconnectTimer) return

    wx.showToast({ title: '设备断开，正在重连', icon: 'none' })
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null
      if (this.data.practicing && !this.data.connected) {
        this._endPractice()
        wx.showToast({ title: '重连超时，练习已结束', icon: 'none' })
      }
    }, config.TRAINING_RECONNECT_GRACE_MS || 10000)
  },

  _clearReconnectTimer() {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
  },

  _endPractice() {
    this._clearReconnectTimer()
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
        // v1.2 掉拍头
        dropScore: hitData.dropScore,
        dropAngleDeg: hitData.dropAngleDeg,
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
      motionFeedback: this._generateMotionFeedback(hitData)
    })

    setTimeout(() => {
      this.setData({ speedAnimating: false })
    }, 200)

    // 语音播报
    if (this.data.voiceEnabled) {
      this._speakSpeed(speed, unit)
    }
  },

  /**
   * v1.2 生成动作反馈文字
   */
  _generateMotionFeedback(hitData) {
    const config = require('../../utils/config')
    const parts = []

    // 掉拍头评价
    const ds = hitData.dropScore || 0
    if (ds >= config.DROP_SCORE_GOOD) {
      parts.push({ label: '掉拍头', value: ds + '%', cls: 'good' })
    } else if (ds >= config.DROP_SCORE_FAIR) {
      parts.push({ label: '掉拍头', value: ds + '%', cls: 'fair' })
    } else {
      parts.push({ label: '掉拍头', value: ds + '%', cls: 'weak' })
    }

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
  _playAudioSequence(keys, index) {
    if (index >= keys.length) return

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
      this._playAudioSequence(keys, index + 1)
    })

    ctx.onError((err) => {
      ctx.offEnded()
      ctx.offError()
      console.warn(`[Voice] 播放 ${keys[index]}.mp3 失败:`, err)
      this._playAudioSequence(keys, index + 1)
    })

    ctx.play()
  },

  _speakSpeed(speed, unit) {
    try {
      const roundedSpeed = Math.round(speed)
      const keys = this._numberToAudioKeys(roundedSpeed)
      keys.push(unit === 'kmh' ? 'kmh' : 'mph')
      console.log(`[Voice] 播报 ${roundedSpeed} → [${keys.join(', ')}]`)

      // 停止所有正在播放的上下文
      audioPool.forEach(ctx => {
        ctx.stop()
        ctx.offEnded()
        ctx.offError()
      })

      this._playAudioSequence(keys, 0)
    } catch (e) {
      console.log('语音播报异常:', e)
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
