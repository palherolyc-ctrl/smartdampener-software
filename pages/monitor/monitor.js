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
  upwardForce: 'coach_upward_force.wav',
  improvedKeep: 'coach_improved_keep.wav',
  findBall: 'coach_find_ball.wav'
}

const DIAGNOSIS_HIT_TARGET = 5
const FOCUSED_HIT_TARGET = 10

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
    aiMode: 'idle',
    diagnosisTarget: DIAGNOSIS_HIT_TARGET,
    diagnosisCount: 0,
    diagnosisReport: null,
    focusedTarget: FOCUSED_HIT_TARGET,
    focusedCount: 0,
    focusedFeedback: null,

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
    this.practiceMode = 'normal'
    this.diagnosisHits = []
    this.focusedHits = []
    this.focusedBaselineRatio = 0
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
    this._startPracticeSession('normal')
  },

  startAIDiagnosis() {
    this.diagnosisHits = []
    this.setData({
      aiMode: 'diagnosis',
      diagnosisCount: 0,
      diagnosisReport: null,
      focusedCount: 0,
      focusedFeedback: null,
      coachSuggestionText: '',
      coachSuggestionReason: ''
    })
    this._startPracticeSession('diagnosis')
  },

  showPlanIntro() {
    this.setData({ aiMode: 'intro' })
  },

  startFocusedTraining() {
    const report = this.data.diagnosisReport || {}
    this.focusedHits = []
    this.focusedBaselineRatio = report.avgAxialRatio || 0
    this.setData({
      aiMode: 'focused',
      focusedCount: 0,
      focusedFeedback: null,
      coachSuggestionText: '',
      coachSuggestionReason: ''
    })
    this._startPracticeSession('focused')
  },

  resetAITraining() {
    if (this.data.practicing) return
    this.diagnosisHits = []
    this.focusedHits = []
    this.focusedBaselineRatio = 0
    this.setData({
      aiMode: 'idle',
      diagnosisCount: 0,
      diagnosisReport: null,
      focusedCount: 0,
      focusedFeedback: null,
      coachSuggestionText: '',
      coachSuggestionReason: ''
    })
  },

  _startPracticeSession(mode) {
    if (!this.data.connected) {
      wx.showToast({ title: '请先连接设备', icon: 'none' })
      return
    }

    this.practiceMode = mode
    this.bleManager.onData(this._handleBLEData)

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

    console.log('[Monitor] 练习已开始, mode:', mode, ', hitDetector:', !!this.hitDetector, ', bleManager.connected:', this.bleManager.connected)
    wx.showToast({ title: mode === 'diagnosis' ? '开始5拍诊断' : mode === 'focused' ? '专项训练开始' : '练习开始', icon: 'success' })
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
    const hadHits = this.currentSession && this.currentSession.hits.length > 0
    this._stopPracticeRuntime(true)
    this.practiceMode = 'idle'
    if (hadHits) {
      wx.showToast({ title: '练习已保存', icon: 'success' })
    }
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

  _buildHitRecord(hitData, hitCount, extra = {}) {
    return {
      index: hitCount,
      timestamp: new Date(hitData.timestamp).toISOString(),
      speed_kmh: hitData.speed_kmh,
      speed_mph: hitData.speed_mph,
      omega_y: hitData.omega_y,
      omega_z: hitData.omega_z,
      omega_total: hitData.omega_total,
      saturated: hitData.saturated,
      axialRotationRatio: hitData.axialRotationRatio,
      peakAxialRotation: hitData.peakAxialRotation,
      waveform: hitData.waveform,
      ...extra
    }
  },

  _onHitDetected(hitData) {
    const unit = this.data.unit
    const speed = unit === 'kmh' ? hitData.speed_kmh : hitData.speed_mph
    const hitCount = this.data.hitCount + 1

    if (this.practiceMode === 'diagnosis') {
      this._handleDiagnosisHit(hitData, speed, unit, hitCount)
      return
    }

    if (this.practiceMode === 'focused') {
      this._handleFocusedTrainingHit(hitData, speed, unit, hitCount)
      return
    }

    const coachSuggestion = this._generateCoachSuggestion(hitData)

    // 更新会话数据
    if (this.currentSession) {
      this.currentSession.hits.push(this._buildHitRecord(hitData, hitCount, {
        coachSuggestion: coachSuggestion.text,
        coachReason: coachSuggestion.reason
      }))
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

  _handleDiagnosisHit(hitData, speed, unit, hitCount) {
    const record = this._buildHitRecord(hitData, hitCount, {
      coachSuggestion: '5拍诊断',
      coachReason: '用于生成训练计划'
    })

    if (this.currentSession) {
      this.currentSession.hits.push(record)
    }

    this.diagnosisHits.push({
      speed_kmh: hitData.speed_kmh || 0,
      omega_total: hitData.omega_total || 0,
      axialRotationRatio: hitData.axialRotationRatio || 0,
      peakAxialRotation: hitData.peakAxialRotation || 0,
      saturated: !!hitData.saturated
    })

    const stats = this._calculateDisplayStats(unit, speed)
    const count = Math.min(this.diagnosisHits.length, DIAGNOSIS_HIT_TARGET)
    this.setData({
      displaySpeed: speed,
      hitCount,
      maxSpeed: stats.maxSpeed,
      avgSpeed: stats.avgSpeed,
      speedAnimating: true,
      saturatedWarning: hitData.saturated,
      diagnosisCount: count,
      motionFeedback: this._generateMotionFeedback(hitData)
    })

    setTimeout(() => {
      this.setData({ speedAnimating: false })
    }, 200)

    this._speakHitFeedback(speed, unit, null)

    if (this.diagnosisHits.length >= DIAGNOSIS_HIT_TARGET) {
      const report = this._buildDiagnosisReport()
      this._finishDiagnosis(report)
    }
  },

  _handleFocusedTrainingHit(hitData, speed, unit, hitCount) {
    const previous = this.focusedHits.length > 0 ? this.focusedHits[this.focusedHits.length - 1] : null
    const feedback = this._generateFocusedFeedback(hitData, previous, hitCount)

    if (this.currentSession) {
      this.currentSession.hits.push(this._buildHitRecord(hitData, hitCount, {
        coachSuggestion: feedback.voiceText,
        coachReason: feedback.suggestionText
      }))
    }

    this.focusedHits.push({
      speed_kmh: hitData.speed_kmh || 0,
      axialRotationRatio: hitData.axialRotationRatio || 0,
      saturated: !!hitData.saturated
    })

    const stats = this._calculateDisplayStats(unit, speed)
    const count = Math.min(this.focusedHits.length, FOCUSED_HIT_TARGET)
    this.setData({
      displaySpeed: speed,
      hitCount,
      maxSpeed: stats.maxSpeed,
      avgSpeed: stats.avgSpeed,
      speedAnimating: true,
      saturatedWarning: hitData.saturated,
      focusedCount: count,
      focusedFeedback: feedback,
      motionFeedback: this._generateMotionFeedback(hitData),
      coachSuggestionText: feedback.voiceText,
      coachSuggestionReason: feedback.suggestionText,
      coachSuggestionCls: feedback.cls
    })

    setTimeout(() => {
      this.setData({ speedAnimating: false })
    }, 200)

    this._speakHitFeedback(speed, unit, {
      code: feedback.voiceCode,
      text: feedback.voiceText
    })

    if (this.focusedHits.length >= FOCUSED_HIT_TARGET) {
      setTimeout(() => {
        if (this.practiceMode === 'focused') {
          this._completeFocusedTraining()
        }
      }, 800)
    }
  },

  _calculateDisplayStats(unit, fallbackSpeed) {
    const speeds = this.currentSession && this.currentSession.hits.length > 0
      ? this.currentSession.hits.map(h => unit === 'kmh' ? h.speed_kmh : h.speed_mph)
      : [fallbackSpeed]
    return {
      maxSpeed: Math.max(...speeds),
      avgSpeed: Math.round(speeds.reduce((a, b) => a + b, 0) / speeds.length * 10) / 10
    }
  },

  _buildDiagnosisReport() {
    const hits = this.diagnosisHits
    const avg = (field) => {
      if (!hits.length) return 0
      return hits.reduce((sum, h) => sum + (h[field] || 0), 0) / hits.length
    }
    const ratios = hits.map(h => h.axialRotationRatio || 0)
    const lowAxialCount = hits.filter(h => (h.axialRotationRatio || 0) < config.COACH_MIN_AXIAL_RATIO).length
    const saturatedCount = hits.filter(h => h.saturated).length
    const avgSpeed = Math.round(avg('speed_kmh'))
    const avgAxialRatio = Math.round(avg('axialRotationRatio'))
    const axialRange = ratios.length ? Math.round(Math.max(...ratios) - Math.min(...ratios)) : 0

    return {
      avgSpeed,
      avgAxialRatio,
      axialRange,
      saturatedCount,
      lowAxialCount,
      mainIssueText: lowAxialCount >= 3
        ? '多数击球内旋参与偏少，容易变成推拍'
        : axialRange >= config.COACH_UNSTABLE_RATIO_RANGE
          ? '内旋表现波动较大，动作释放还不稳定'
          : '整体表现可以，继续巩固拍框领先的感觉',
      recommendationTitle: '拍框先上专项',
      recommendationReason: '先别急着把拍面对准球，先用拍框往上找球，让拍面到最后再转出来。'
    }
  },

  _finishDiagnosis(report) {
    this._stopPracticeRuntime(false)
    this.practiceMode = 'idle'
    this.setData({
      aiMode: 'report',
      practicing: false,
      diagnosisReport: report,
      coachSuggestionText: '',
      coachSuggestionReason: '',
      focusedFeedback: null
    })
    wx.showToast({ title: '诊断完成', icon: 'success' })
  },

  _generateFocusedFeedback(hitData, previous, hitCount) {
    const ratio = Math.round(hitData.axialRotationRatio || 0)
    const speed = Math.round(hitData.speed_kmh || 0)

    if (hitData.saturated) {
      return {
        title: `第 ${hitCount} 拍`,
        speedText: `拍头速度：可能被低估`,
        ratioText: `内旋参与：数据不稳定`,
        comparisonText: previous ? '这一拍数据波动较大' : '先建立本轮基准',
        suggestionText: '先放松握拍，再用拍框找球。',
        voiceCode: 'findBall',
        voiceText: '没上拍好，再用拍框找球',
        cls: 'declined'
      }
    }

    if (!previous) {
      return {
        title: `第 ${hitCount} 拍`,
        speedText: `拍头速度：${speed} km/h`,
        ratioText: `内旋参与：${ratio}%`,
        comparisonText: '先建立本轮基准',
        suggestionText: '下一拍记住：拍框先上，像扔球一样往上甩。',
        voiceCode: 'frameUp',
        voiceText: '拍框先上',
        cls: 'neutral'
      }
    }

    const prevRatio = previous.axialRotationRatio || 0
    const delta = Math.round(ratio - prevRatio)
    const improved = delta >= 0

    return {
      title: `第 ${hitCount} 拍`,
      speedText: `拍头速度：${speed} km/h`,
      ratioText: `内旋参与：${ratio}%`,
      comparisonText: `比上一拍${improved ? '高' : '低'} ${Math.abs(delta)}%`,
      suggestionText: improved
        ? '有进步，保持。下一拍继续用拍框找球，快碰到球时再让拍面转出来。'
        : '没上拍好。下一拍再用拍框找球，别急着把拍面对准球。',
      voiceCode: improved ? 'improvedKeep' : 'findBall',
      voiceText: improved ? '有进步，保持' : '没上拍好，再用拍框找球',
      cls: improved ? 'improved' : 'declined'
    }
  },

  _completeFocusedTraining() {
    this._stopPracticeRuntime(true)
    this.practiceMode = 'idle'
    this.setData({
      aiMode: 'focusedDone',
      practicing: false
    })
    wx.showToast({ title: '专项训练完成', icon: 'success' })
  },

  _stopPracticeRuntime(saveSession) {
    if (this.practiceTimer) {
      clearInterval(this.practiceTimer)
      this.practiceTimer = null
    }

    if (saveSession && this.currentSession && this.currentSession.hits.length > 0) {
      storage.saveSession(this.currentSession)
    }

    if (app.globalData.settings.rawDataEnabled && this.rawDataBuffer.length > 0 && this.currentSession) {
      storage.saveRawData(this.currentSession.sessionId, this.rawDataBuffer)
      this.rawDataBuffer = []
    }

    this.bleManager.onData(null)
    this.hitDetector = null
    this.currentSession = null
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
