const { getBLEManager } = require('../../utils/ble')
const protocol = require('../../utils/protocol')
const storage = require('../../utils/storage')

const app = getApp()
const MAX_DISPLAY_FRAMES = 50

Page({
  data: {
    connected: false,
    rawDataEnabled: false,
    recentFrames: [],
    frameCount: 0,
    scrollTarget: '',
    savedSessions: []
  },

  onLoad() {
    this.bleManager = getBLEManager()
    this._frameIdCounter = 0
  },

  onShow() {
    this.setData({
      connected: app.globalData.bleConnected,
      rawDataEnabled: app.globalData.settings.rawDataEnabled
    })

    this._loadSavedRawData()

    if (app.globalData.bleConnected && app.globalData.settings.rawDataEnabled) {
      this._startListening()
    }
  },

  onHide() {
    // 停止监听（页面隐藏时）
    this.bleManager.onData(null)
  },

  _startListening() {
    const startTime = Date.now()

    this.bleManager.onData((rawFrame) => {
      this._frameIdCounter++
      const frameId = this._frameIdCounter
      const t = Date.now() - startTime

      let frames = this.data.recentFrames
      frames.push({
        id: frameId,
        t,
        gx: rawFrame.gx,
        gy: rawFrame.gy,
        gz: rawFrame.gz,
        ax: rawFrame.ax,
        ay: rawFrame.ay,
        az: rawFrame.az
      })

      // 只保留最近 N 帧用于显示
      if (frames.length > MAX_DISPLAY_FRAMES) {
        frames = frames.slice(-MAX_DISPLAY_FRAMES)
      }

      this.setData({
        recentFrames: frames,
        frameCount: this._frameIdCounter,
        scrollTarget: `frame_${frameId}`
      })
    })
  },

  _loadSavedRawData() {
    const sessions = storage.getSessions()
    const saved = []
    sessions.forEach(s => {
      const rawData = storage.getRawData(s.sessionId)
      if (rawData && rawData.frames && rawData.frames.length > 0) {
        saved.push({
          sessionId: s.sessionId,
          frameCount: rawData.frames.length
        })
      }
    })
    this.setData({ savedSessions: saved })
  },

  exportRawData(e) {
    const sessionId = e.currentTarget.dataset.sessionId
    const rawData = storage.getRawData(sessionId)
    if (!rawData || !rawData.frames.length) {
      wx.showToast({ title: '无数据', icon: 'none' })
      return
    }

    const csv = storage.exportRawDataCSV(rawData)
    storage.exportFile(csv, `rawdata_${sessionId}.csv`)
  }
})
