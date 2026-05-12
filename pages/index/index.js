const { getBLEManager } = require('../../utils/ble')
const config = require('../../utils/config')

const app = getApp()

Page({
  data: {
    scanning: false,
    devices: [],
    connectionState: 'disconnected', // disconnected | connecting | connected
    statusText: '未连接',
    connectedDevice: ''
  },

  onLoad() {
    this.bleManager = getBLEManager()
    this._setupBLECallbacks()
  },

  onShow() {
    // 同步全局连接状态
    if (app.globalData.bleConnected) {
      this.setData({
        connectionState: 'connected',
        statusText: '已连接',
        connectedDevice: app.globalData.deviceName
      })
    } else {
      this.setData({
        connectionState: 'disconnected',
        statusText: '未连接',
        connectedDevice: ''
      })
    }
  },

  onUnload() {
    this._stopScan()
    if (this._unsubscribeState) this._unsubscribeState()
  },

  _setupBLECallbacks() {
    this._unsubscribeState = this.bleManager.onStateChange((state, detail) => {
      switch (state) {
        case 'connecting':
          this.setData({ connectionState: 'connecting', statusText: '连接中...' })
          break
        case 'connected':
          this.setData({
            connectionState: 'connected',
            statusText: '已连接',
            scanning: false,
            devices: []
          })
          app.globalData.bleConnected = true
          app.globalData.deviceId = this.bleManager.deviceId
          wx.showToast({ title: '连接成功', icon: 'success' })
          break
        case 'disconnected':
          this.setData({
            connectionState: 'disconnected',
            statusText: '未连接',
            connectedDevice: ''
          })
          app.globalData.bleConnected = false
          app.globalData.deviceId = null
          break
        case 'connect_fail':
          this.setData({ connectionState: 'disconnected', statusText: '连接失败' })
          wx.showToast({ title: '连接失败', icon: 'none' })
          break
        case 'reconnecting':
          this.setData({
            connectionState: 'connecting',
            statusText: `重连中(${detail.attempt}/${config.RECONNECT_MAX_ATTEMPTS})...`
          })
          break
        case 'reconnect_failed':
          this.setData({ connectionState: 'disconnected', statusText: '重连失败' })
          wx.showToast({ title: '重连失败', icon: 'none' })
          break
      }
    })

    this.bleManager.onDeviceFound((device) => {
      const devices = this.data.devices
      // 去重
      const exists = devices.find(d => d.deviceId === device.deviceId)
      if (exists) {
        exists.RSSI = device.RSSI
        this.setData({ devices: [...devices] })
      } else {
        device.isTarget = device.name.toLowerCase().includes(config.TARGET_DEVICE_NAME)
        // 目标设备排在前面
        if (device.isTarget) {
          devices.unshift(device)
        } else {
          devices.push(device)
        }
        this.setData({ devices: [...devices] })
      }
    })
  },

  async startScan() {
    if (this.data.scanning) return

    this.setData({ devices: [], scanning: true })
    console.log('[INDEX] 开始扫描...')

    try {
      await this.bleManager.initBluetooth()
      console.log('[INDEX] 蓝牙适配器初始化成功')
      await this.bleManager.startScan()
      console.log('[INDEX] 扫描启动成功')

      // 10 秒后自动停止扫描
      this._scanTimer = setTimeout(() => {
        this._stopScan()
      }, 10000)
    } catch (err) {
      this.setData({ scanning: false })
      if (err.errCode === 10001) {
        wx.showModal({
          title: '提示',
          content: '请先开启手机蓝牙',
          showCancel: false
        })
      } else {
        wx.showToast({ title: '扫描失败', icon: 'none' })
      }
    }
  },

  _stopScan() {
    if (this._scanTimer) {
      clearTimeout(this._scanTimer)
      this._scanTimer = null
    }
    this.bleManager.stopScan()
    this.setData({ scanning: false })
  },

  async connectDevice(e) {
    if (this.data.connectionState !== 'disconnected') return

    const { deviceId, deviceName } = e.currentTarget.dataset
    console.log('[INDEX] 尝试连接设备:', deviceName, deviceId)
    this.setData({ connectedDevice: deviceName })
    app.globalData.deviceName = deviceName

    this._stopScan()

    try {
      this.bleManager.enableAutoReconnect(true)
      await this.bleManager.connect(deviceId)
      console.log('[INDEX] 连接流程完成, serviceId:', this.bleManager.serviceId, 'charId:', this.bleManager.characteristicId)
    } catch (err) {
      console.error('[INDEX] 连接失败:', err)
    }
  },

  async disconnectDevice() {
    wx.showModal({
      title: '提示',
      content: '确定断开蓝牙连接？',
      success: async (res) => {
        if (res.confirm) {
          await this.bleManager.disconnect()
        }
      }
    })
  }
})
