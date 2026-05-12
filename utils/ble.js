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
    this._notifyStateChange('connecting')

    try {
      await this.stopScan()
      await this._createConnection(deviceId)
      this.connected = true
      this.connecting = false
      this.reconnectAttempts = 0
      this._notifyStateChange('connected')

      // 发现服务并订阅
      await this._discoverAndSubscribe(deviceId)
    } catch (err) {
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

  async _discoverAndSubscribe(deviceId) {
    // 获取服务列表
    const services = await this._getServices(deviceId)
    console.log('[BLE] 发现服务数量:', services.length)
    services.forEach(s => console.log('[BLE]   Service UUID:', s.uuid))

    let targetService = null
    let targetCharacteristic = null

    // 策略 1：优先使用经验证的实际设备 UUID
    const actualServiceUUID = config.ACTUAL_SERVICE_UUID.toUpperCase()
    const actualNotifyUUID = config.ACTUAL_NOTIFY_UUID.toUpperCase()

    for (const service of services) {
      if (service.uuid.toUpperCase() === actualServiceUUID) {
        console.log('[BLE] 匹配到实际设备 Service:', service.uuid)
        const chars = await this._getCharacteristics(deviceId, service.uuid)
        chars.forEach(c => console.log('[BLE]   Char:', c.uuid, JSON.stringify(c.properties)))
        for (const char of chars) {
          if (char.uuid.toUpperCase() === actualNotifyUUID) {
            targetService = service.uuid
            targetCharacteristic = char.uuid
            console.log('[BLE] 匹配到实际设备 Notify Char:', char.uuid)
            break
          }
        }
        // 如果 UUID 完全匹配但未找到对应 Char，尝试 service 下任意 notify
        if (!targetCharacteristic) {
          for (const char of chars) {
            if (char.properties.notify) {
              targetService = service.uuid
              targetCharacteristic = char.uuid
              console.log('[BLE] 在实际 Service 中找到 notify:', char.uuid)
              break
            }
          }
        }
        if (targetCharacteristic) break
      }
    }

    // 策略 2：尝试 PB-03 默认 UUID (FFF0/FFF1)
    if (!targetCharacteristic) {
      for (const service of services) {
        const uuid = service.uuid.toUpperCase()
        if (uuid.includes(config.DEFAULT_SERVICE_UUID)) {
          console.log('[BLE] 匹配到默认 Service:', service.uuid)
          const chars = await this._getCharacteristics(deviceId, service.uuid)
          chars.forEach(c => console.log('[BLE]   Char:', c.uuid, JSON.stringify(c.properties)))
          for (const char of chars) {
            if (char.properties.notify && char.uuid.toUpperCase().includes(config.DEFAULT_NOTIFY_UUID)) {
              targetService = service.uuid
              targetCharacteristic = char.uuid
              break
            }
          }
          if (targetCharacteristic) break
        }
      }
    }

    // 策略 3：全量扫描找任意 notify
    if (!targetCharacteristic) {
      console.log('[BLE] 前两策略未匹配，回退全量扫描...')
      for (const service of services) {
        const chars = await this._getCharacteristics(deviceId, service.uuid)
        console.log('[BLE] Service:', service.uuid, '特征值数量:', chars.length)
        chars.forEach(c => console.log('[BLE]   Char:', c.uuid, JSON.stringify(c.properties)))
        for (const char of chars) {
          if (char.properties.notify) {
            targetService = service.uuid
            targetCharacteristic = char.uuid
            console.log('[BLE] 找到 notify 特征值:', char.uuid)
            break
          }
        }
        if (targetCharacteristic) break
      }
    }

    if (!targetService || !targetCharacteristic) {
      console.error('[BLE] 未找到任何具有 notify 属性的特征值')
      throw new Error('未找到数据通知特征值')
    }

    console.log('[BLE] ✅ 目标 Service:', targetService)
    console.log('[BLE] ✅ 目标 Notify Characteristic:', targetCharacteristic)

    this.serviceId = targetService
    this.characteristicId = targetCharacteristic

    // 订阅通知——设备会自动开始推送数据
    await this._enableNotify(deviceId, targetService, targetCharacteristic)
    console.log('[BLE] Notify 订阅成功，等待设备推送数据...')

    // 移除旧的数据监听器，防止重连时重复注册
    if (this._bleDataListener) {
      wx.offBLECharacteristicValueChange(this._bleDataListener)
      console.log('[BLE] 已移除旧的数据监听器')
    }

    // 监听数据
    this._dataLogCount = 0
    this._bleDataListener = (res) => {
      this._dataLogCount++
      // 前 5 条数据打印详细日志
      if (this._dataLogCount <= 5) {
        const bytes = new Uint8Array(res.value)
        const hex = Array.from(bytes).map(b => b.toString(16).padStart(2, '0')).join(' ')
        console.log(`[BLE] 收到数据 #${this._dataLogCount}, charId=${res.characteristicId.substring(0,8)}..., ${res.value.byteLength}字节: ${hex}`)
      } else if (this._dataLogCount === 6) {
        console.log('[BLE] 后续数据接收正常，不再逐条打印')
      } else if (this._dataLogCount % 200 === 0) {
        console.log(`[BLE] 数据接收中... 已收到 ${this._dataLogCount} 条通知`)
      }

      if (res.characteristicId === this.characteristicId) {
        this._handleData(res.value)
      } else {
        console.warn('[BLE] 收到非目标特征值数据:', res.characteristicId)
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
