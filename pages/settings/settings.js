const app = getApp()

Page({
  data: {
    unit: 'kmh',
    radius: 0.30,
    radiusSlider: 30,
    voiceEnabled: true,
    rawDataEnabled: false
  },

  onShow() {
    const settings = app.globalData.settings
    this.setData({
      unit: settings.unit,
      radius: settings.radius,
      radiusSlider: Math.round(settings.radius * 100),
      voiceEnabled: settings.speedVoiceEnabled !== false || settings.coachVoiceEnabled !== false,
      rawDataEnabled: settings.rawDataEnabled
    })
  },

  setUnit(e) {
    const unit = e.currentTarget.dataset.unit
    this.setData({ unit })
    app.globalData.settings.unit = unit
    app.saveSettings()
  },

  onRadiusSliderChange(e) {
    const value = e.detail.value
    const radius = value / 100
    this.setData({
      radius: radius,
      radiusSlider: value
    })
    app.globalData.settings.radius = radius
    app.saveSettings()
  },

  setRadius(e) {
    const value = parseFloat(e.currentTarget.dataset.value)
    this.setData({
      radius: value,
      radiusSlider: Math.round(value * 100)
    })
    app.globalData.settings.radius = value
    app.saveSettings()
  },

  toggleVoice(e) {
    const enabled = e.detail.value
    this.setData({ voiceEnabled: enabled })
    app.globalData.settings.voiceEnabled = enabled
    app.globalData.settings.speedVoiceEnabled = enabled
    app.globalData.settings.coachVoiceEnabled = enabled
    app.saveSettings()
  },

  toggleRawData(e) {
    const enabled = e.detail.value
    if (enabled) {
      wx.showModal({
        title: '提示',
        content: '开启后将记录所有传感器原始数据，将占用较多存储空间（约3.6MB/小时）。确定开启？',
        success: (res) => {
          if (res.confirm) {
            this.setData({ rawDataEnabled: true })
            app.globalData.settings.rawDataEnabled = true
            app.saveSettings()
          } else {
            this.setData({ rawDataEnabled: false })
          }
        }
      })
    } else {
      this.setData({ rawDataEnabled: false })
      app.globalData.settings.rawDataEnabled = false
      app.saveSettings()
    }
  },

  goToRawData() {
    wx.navigateTo({
      url: '/pages/rawdata/rawdata'
    })
  },

  clearAllData() {
    wx.showModal({
      title: '清除所有数据',
      content: '将删除所有练习记录和原始数据，此操作不可恢复！',
      confirmColor: '#e53935',
      success: (res) => {
        if (res.confirm) {
          try {
            wx.clearStorageSync()
            // 重新保存当前设置
            app.saveSettings()
            wx.showToast({ title: '已清除', icon: 'success' })
          } catch (e) {
            wx.showToast({ title: '清除失败', icon: 'none' })
          }
        }
      }
    })
  }
})
