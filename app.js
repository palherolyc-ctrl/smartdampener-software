App({
  globalData: {
    // BLE 连接状态
    bleConnected: false,
    deviceId: null,
    serviceId: null,
    characteristicId: null,
    deviceName: '',

    // 当前练习会话
    currentSession: null,

    // 设置
    settings: {
      unit: 'kmh',         // 'kmh' 或 'mph'
      radius: 0.30,        // 等效旋转半径 (m)
      voiceEnabled: true,   // 兼容旧版语音总开关
      speedVoiceEnabled: true,  // 速度播报
      coachVoiceEnabled: true,  // 教练口令播报
      rawDataEnabled: false  // 原始数据记录
    }
  },

  onLaunch() {
    this.loadSettings()
  },

  loadSettings() {
    try {
      const settings = wx.getStorageSync('settings')
      if (settings) {
        this.globalData.settings = Object.assign(this.globalData.settings, settings)
        if (settings.speedVoiceEnabled == null) {
          this.globalData.settings.speedVoiceEnabled = settings.voiceEnabled !== false
        }
        if (settings.coachVoiceEnabled == null) {
          this.globalData.settings.coachVoiceEnabled = settings.voiceEnabled !== false
        }
      }
    } catch (e) {
      console.error('加载设置失败:', e)
    }
  },

  saveSettings() {
    try {
      wx.setStorageSync('settings', this.globalData.settings)
    } catch (e) {
      console.error('保存设置失败:', e)
    }
  }
})
