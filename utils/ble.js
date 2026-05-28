const config = require('./config')
const protocol = require('./protocol')

class BLEManager {
  constructor() {
    this.deviceId = null
    this.serviceId = null
    this.characteristicId = null
    this.writeCharacteristicId = null
    this.connected = false
    this.connecting = false
    this.residualBuffer = new ArrayBuffer(0)
    this.reconnectAttempts = 0
    this.mtu = null
    this.platform = ''

    this._onDataCallback = null
    this._stateChangeListeners = []
    this._onDeviceFoundCallback = null
    this._reconnectTimer = null
    this._autoReconnect = true
  }

  onData(callback) {
    this._onDataCallback = callback
  }

  onStateChange(callback) {
    if (!this._stateChangeListeners.includes(callback)) {
      this._stateChangeListeners.push(callback)
    }
    return () => {
      this._stateChangeListeners = this._stateChangeListeners.filter(cb => cb !== callback)
    }
  }

  onDeviceFound(callback) {
    this._onDeviceFoundCallback = callback
  }

  _notifyStateChange(state, detail) {
    this._stateChangeListeners.forEach(cb => {
      try { cb(state, detail) } catch (e) { console.error('[BLE] stateChange listener error:', e) }
    })
  }

  /**
   * 初始化蓝牙适配器
   */
  initBluetooth() {
    return new Promise((resolve, reject) => {
      wx.openBluetoothAdapter({
        success: () => {
          this._listenAdapterState()
          this._listenConnectionState()
          resolve()
        },
        fail: (err) => {
          reject(err)
        }
      })
    })
  }

  _listenAdapterState() {
    wx.onBluetoothAdapterStateChange((res) => {
      if (!res.available) {
        this._notifyStateChange('adapter_off')
      }
    })
  }

  _listenConnectionState() {
    wx.onBLEConnectionStateChange((res) => {
      if (res.deviceId === this.deviceId && !res.connected) {
        this.connected = false
        this._notifyStateChange('disconnected')
        if (this._autoReconnect) {
          this._tryReconnect()
        }
      }
    })
  }

  /**
   * 开始扫描 BLE 设备
   */
  startScan() {
    return new Promise((resolve, reject) => {
      wx.startBluetoothDevicesDiscovery({
        allowDuplicatesKey: false,
        success: () => {
          wx.onBluetoothDeviceFound((res) => {
            const devices = res.devices.filter(d => {
              return d.name || d.localName
            })
            if (this._onDeviceFoundCallback) {
              devices.forEach(d => {
                this._onDeviceFoundCallback({
                  deviceId: d.deviceId,
                  name: d.name || d.localName || '未知设备',
                  RSSI: d.RSSI
                })
              })
            }
          })
          resolve()
        },
        fail: reject
      })
    })
  }

  /**
   * 停止扫描
   */
  stopScan() {
    return new Promise((resolve) => {
      wx.stopBluetoothDevicesDiscovery({
        success: resolve,
        fail: resolve
      })
    })
  }

  /**
   * 连接指定设备
   */
  async connect(deviceId) {
    if (this.connecting) return
    this.connecting = true
    this.deviceId = deviceId
    this.serviceId = null
    this.characteristicId = null
    this.writeCharacteristicId = null
    this.connected = false
    this.mtu = null
    this.residualBuffer = new ArrayBuffer(0)
    this._notifyStateChange('connecting')

    try {
      await this.stopScan()
      await this._createConnection(deviceId)
      await this._prepareLink(deviceId)

      // 发现服务并订阅
      await this._discoverAndSubscribe(deviceId)

      this.connected = true
      this.connecting = false
      this.reconnectAttempts = 0
      this._notifyStateChange('connected')
    } catch (err) {
      this.connected = false
      this.connecting = false
      this._notifyStateChange('connect_fail', err)
      throw err
    }
  }

  _createConnection(deviceId) {
    return new Promise((resolve, reject) => {
      wx.createBLEConnection({
        deviceId,
        timeout: 10000,
        success: resolve,
        fail: reject
      })
    })
  }

  async _prepareLink(deviceId) {
    const platform = this._getPlatform()
    if (platform !== 'android') {
      return
    }

    await this._setConnectionPriority(deviceId)
    await this._setPreferredMTU(deviceId)
  }

  _getPlatform() {
    try {
      const info = wx.getSystemInfoSync ? wx.getSystemInfoSync() : {}
      const platform = (info.platform || '').toLowerCase()
      this.platform = platform
      return platform
    } catch (e) {
      console.warn('[BLE] getSystemInfoSync failed:', e)
      return ''
    }
  }

  _setConnectionPriority(deviceId) {
    if (typeof wx.setBLEConnectionPriority !== 'function') {
      return Promise.resolve()
    }

    return new Promise((resolve) => {
      wx.setBLEConnectionPriority({
        deviceId,
        priority: 'high',
        success: () => {
          console.log('[BLE] Android connection priority set to high')
          resolve()
        },
        fail: (err) => {
          console.warn('[BLE] Android connection priority failed:', err)
          resolve()
        }
      })
    })
  }

  _setPreferredMTU(deviceId) {
    if (typeof wx.setBLEMTU !== 'function') {
      return Promise.resolve()
    }

    const mtu = config.ANDROID_PREFERRED_MTU || 247
    return new Promise((resolve) => {
      wx.setBLEMTU({
        deviceId,
        mtu,
        success: (res) => {
          this.mtu = res && res.mtu ? res.mtu : mtu
          console.log('[BLE] Android MTU requested:', mtu, 'result:', this.mtu)
          resolve()
        },
        fail: (err) => {
          this.mtu = null
          console.warn('[BLE] Android MTU request failed, keep default:', err)
          resolve()
        }
      })
    })
  }

  async _discoverAndSubscribe(deviceId) {
    const services = await this._getServices(deviceId)
    console.log('[BLE] Services found:', services.length)
    services.forEach(s => console.log('[BLE]   Service UUID:', s.uuid))

    let targetService = null
    let targetCharacteristic = null

    const inspectService = async (service) => {
      const chars = await this._getCharacteristics(deviceId, service.uuid)
      chars.forEach(c => console.log('[BLE]   Char:', c.uuid, JSON.stringify(c.properties)))
      this._rememberWriteCharacteristic(chars)
      return chars
    }

    const actualServiceUUID = config.ACTUAL_SERVICE_UUID.toUpperCase()
    const actualNotifyUUID = config.ACTUAL_NOTIFY_UUID.toUpperCase()

    for (const service of services) {
      if (service.uuid.toUpperCase() !== actualServiceUUID) continue
      const chars = await inspectService(service)
      const exact = chars.find(c => c.uuid.toUpperCase() === actualNotifyUUID)
      const fallback = chars.find(c => c.properties && c.properties.notify)
      const char = exact || fallback
      if (char) {
        targetService = service.uuid
        targetCharacteristic = char.uuid
        break
      }
    }

    if (!targetCharacteristic) {
      for (const service of services) {
        const uuid = service.uuid.toUpperCase()
        if (!uuid.includes(config.DEFAULT_SERVICE_UUID)) continue
        const chars = await inspectService(service)
        const exact = chars.find(c => {
          const charUuid = c.uuid.toUpperCase()
          return c.properties && c.properties.notify && charUuid.includes(config.DEFAULT_NOTIFY_UUID)
        })
        const fallback = chars.find(c => c.properties && c.properties.notify)
        const char = exact || fallback
        if (char) {
          targetService = service.uuid
          targetCharacteristic = char.uuid
          break
        }
      }
    }

    if (!targetCharacteristic) {
      for (const service of services) {
        const chars = await inspectService(service)
        const char = chars.find(c => c.properties && c.properties.notify)
        if (char) {
          targetService = service.uuid
          targetCharacteristic = char.uuid
          break
        }
      }
    }

    if (!targetService || !targetCharacteristic) {
      throw new Error('No notify characteristic found')
    }

    this.serviceId = targetService
    this.characteristicId = targetCharacteristic
    this._registerDataListener()

    await this._enableNotify(deviceId, targetService, targetCharacteristic)
    console.log('[BLE] Notify enabled:', targetService, targetCharacteristic)
  }

  _rememberWriteCharacteristic(chars) {
    if (this.writeCharacteristicId) return
    const char = chars.find(c => {
      const props = c.properties || {}
      return props.write || props.writeNoResponse
    })
    if (char) {
      this.writeCharacteristicId = char.uuid
      console.log('[BLE] Write characteristic:', char.uuid)
    }
  }

  _registerDataListener() {
    if (this._bleDataListener) {
      wx.offBLECharacteristicValueChange(this._bleDataListener)
      console.log('[BLE] Old data listener removed')
    }

    this._dataLogCount = 0
    this._bleDataListener = (res) => {
      this._dataLogCount++
      if (this._dataLogCount <= 5) {
        const bytes = new Uint8Array(res.value)
        const hex = Array.from(bytes).map(b => b.toString(16).padStart(2, '0')).join(' ')
        const charId = res.characteristicId || ''
        console.log(`[BLE] RX #${this._dataLogCount}, charId=${charId.substring(0, 8)}..., ${res.value.byteLength} bytes: ${hex}`)
      } else if (this._dataLogCount === 6) {
        console.log('[BLE] RX normal, suppressing per-packet logs')
      } else if (this._dataLogCount % 200 === 0) {
        console.log(`[BLE] RX packets: ${this._dataLogCount}`)
      }

      const currentCharId = (this.characteristicId || '').toUpperCase()
      const incomingCharId = (res.characteristicId || '').toUpperCase()
      if (incomingCharId === currentCharId) {
        this._handleData(res.value)
      } else {
        console.warn('[BLE] Ignored non-target characteristic:', res.characteristicId)
      }
    }
    wx.onBLECharacteristicValueChange(this._bleDataListener)
  }

  _getServices(deviceId) {
    return new Promise((resolve, reject) => {
      // 延迟一下确保连接稳定
      setTimeout(() => {
        wx.getBLEDeviceServices({
          deviceId,
          success: (res) => resolve(res.services),
          fail: reject
        })
      }, 500)
    })
  }

  _getCharacteristics(deviceId, serviceId) {
    return new Promise((resolve, reject) => {
      wx.getBLEDeviceCharacteristics({
        deviceId,
        serviceId,
        success: (res) => resolve(res.characteristics),
        fail: reject
      })
    })
  }

  _enableNotify(deviceId, serviceId, characteristicId) {
    return new Promise((resolve, reject) => {
      wx.notifyBLECharacteristicValueChange({
        deviceId,
        serviceId,
        characteristicId,
        state: true,
        success: resolve,
        fail: reject
      })
    })
  }

  /**
   * 向设备写入命令
   * @param {ArrayBuffer} buffer - 要发送的数据
   */
  writeCommand(buffer) {
    if (!this.writeCharacteristicId) {
      return Promise.reject(new Error('无可用的 Write 特征值'))
    }
    return new Promise((resolve, reject) => {
      wx.writeBLECharacteristicValue({
        deviceId: this.deviceId,
        serviceId: this.serviceId,
        characteristicId: this.writeCharacteristicId,
        value: buffer,
        success: resolve,
        fail: reject
      })
    })
  }

  _handleData(buffer) {
    if (!this._parseLogCount) this._parseLogCount = 0
    const result = protocol.processBuffer(buffer, this.residualBuffer)
    this.residualBuffer = result.residual

    this._parseLogCount++
    if (this._parseLogCount <= 5) {
      console.log(`[BLE] 数据解析 #${this._parseLogCount}: 输入${buffer.byteLength}字节, 解析出${result.frames.length}帧, 残留${result.residual.byteLength}字节`)
      if (result.frames.length > 0) {
        console.log('[BLE] 首帧数据:', JSON.stringify(result.frames[0]))
      }
    } else if (this._parseLogCount % 200 === 0) {
      console.log(`[BLE] 数据解析进行中... #${this._parseLogCount}, 本次${result.frames.length}帧, 残留${result.residual.byteLength}字节`)
    }

    if (result.frames.length > 0) {
      if (this._onDataCallback) {
        result.frames.forEach(frame => {
          this._onDataCallback(frame)
        })
      } else if (this._parseLogCount <= 5) {
        console.warn('[BLE] 解析到数据帧但无数据回调（未开始练习？）')
      }
    }
  }

  _tryReconnect() {
    if (this.reconnectAttempts >= config.RECONNECT_MAX_ATTEMPTS) {
      this._notifyStateChange('reconnect_failed')
      return
    }

    this.reconnectAttempts++
    this._notifyStateChange('reconnecting', { attempt: this.reconnectAttempts })

    this._reconnectTimer = setTimeout(async () => {
      try {
        await this.connect(this.deviceId)
      } catch (e) {
        this._tryReconnect()
      }
    }, config.RECONNECT_INTERVAL)
  }

  /**
   * 主动断开连接
   */
  disconnect() {
    this._autoReconnect = false
    if (this._reconnectTimer) {
      clearTimeout(this._reconnectTimer)
    }

    // 移除 BLE 数据监听器
    if (this._bleDataListener) {
      wx.offBLECharacteristicValueChange(this._bleDataListener)
      this._bleDataListener = null
    }

    return new Promise((resolve) => {
      if (!this.deviceId) {
        resolve()
        return
      }
      wx.closeBLEConnection({
        deviceId: this.deviceId,
        success: () => {
          this.connected = false
          this.residualBuffer = new ArrayBuffer(0)
          this._notifyStateChange('disconnected')
          resolve()
        },
        fail: () => {
          this.connected = false
          this._notifyStateChange('disconnected')
          resolve()
        }
      })
    })
  }

  /**
   * 关闭蓝牙适配器
   */
  closeBluetooth() {
    return new Promise((resolve) => {
      wx.closeBluetoothAdapter({
        success: resolve,
        fail: resolve
      })
    })
  }

  enableAutoReconnect(enable) {
    this._autoReconnect = enable
  }
}

// 单例
let instance = null
function getBLEManager() {
  if (!instance) {
    instance = new BLEManager()
  }
  return instance
}

module.exports = {
  getBLEManager
}
