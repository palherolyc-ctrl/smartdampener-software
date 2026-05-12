const config = require('./config')

const SESSIONS_KEY = 'practice_sessions'
const RAW_DATA_PREFIX = 'raw_data_'

/**
 * 生成会话 ID
 */
function generateSessionId() {
  const now = new Date()
  const pad = (n, len = 2) => String(n).padStart(len, '0')
  return `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`
}

/**
 * 创建新练习会话
 */
function createSession() {
  const sessionId = generateSessionId()
  return {
    sessionId,
    startTime: new Date().toISOString(),
    endTime: null,
    duration: 0,
    unit: 'kmh',
    hitCount: 0,
    maxSpeed: 0,
    avgSpeed: 0,
    hits: []
  }
}

/**
 * 保存练习会话
 */
function saveSession(session) {
  try {
    session.endTime = new Date().toISOString()
    const start = new Date(session.startTime).getTime()
    const end = new Date(session.endTime).getTime()
    session.duration = Math.round((end - start) / 1000)

    // 计算统计数据
    if (session.hits.length > 0) {
      session.hitCount = session.hits.length
      const speeds = session.hits.map(h => h.speed_kmh)
      session.maxSpeed = Math.max(...speeds)
      session.avgSpeed = Math.round(speeds.reduce((a, b) => a + b, 0) / speeds.length * 10) / 10
    }

    const sessions = getSessions()
    sessions.unshift(session)
    wx.setStorageSync(SESSIONS_KEY, sessions)
    return true
  } catch (e) {
    console.error('保存会话失败:', e)
    return false
  }
}

/**
 * 获取所有练习会话
 */
function getSessions() {
  try {
    return wx.getStorageSync(SESSIONS_KEY) || []
  } catch (e) {
    return []
  }
}

/**
 * 获取单个会话详情
 */
function getSession(sessionId) {
  const sessions = getSessions()
  return sessions.find(s => s.sessionId === sessionId) || null
}

/**
 * 删除会话
 */
function deleteSession(sessionId) {
  try {
    let sessions = getSessions()
    sessions = sessions.filter(s => s.sessionId !== sessionId)
    wx.setStorageSync(SESSIONS_KEY, sessions)
    // 同时删除原始数据
    try {
      wx.removeStorageSync(RAW_DATA_PREFIX + sessionId)
    } catch (e) { /* 可能不存在 */ }
    return true
  } catch (e) {
    return false
  }
}

/**
 * 保存原始数据帧
 */
function saveRawData(sessionId, frames) {
  try {
    const key = RAW_DATA_PREFIX + sessionId
    const existing = wx.getStorageSync(key) || { sessionId, frames: [] }
    existing.frames = existing.frames.concat(frames)
    wx.setStorageSync(key, existing)
    return true
  } catch (e) {
    console.error('保存原始数据失败:', e)
    return false
  }
}

/**
 * 获取原始数据
 */
function getRawData(sessionId) {
  try {
    return wx.getStorageSync(RAW_DATA_PREFIX + sessionId) || { sessionId, frames: [] }
  } catch (e) {
    return { sessionId, frames: [] }
  }
}

/**
 * 导出会话为 CSV 字符串
 */
function exportSessionCSV(session) {
  let csv = 'Index,Timestamp,Speed_kmh,Speed_mph,Omega_Y,Omega_Z,Omega_Total,Saturated,AxialRotationRatio,PeakAxialRotation,DropScore,DropAngleDeg\n'
  session.hits.forEach(hit => {
    csv += `${hit.index},${hit.timestamp},${hit.speed_kmh},${hit.speed_mph},${hit.omega_y},${hit.omega_z},${hit.omega_total}`
    csv += `,${hit.saturated || false}`
    csv += `,${hit.axialRotationRatio || 0},${hit.peakAxialRotation || 0}`
    csv += `,${hit.dropScore || 0},${hit.dropAngleDeg != null ? hit.dropAngleDeg : 90}\n`
  })
  return csv
}

/**
 * 导出原始数据为 CSV 字符串
 */
function exportRawDataCSV(rawData) {
  let csv = 'Time_ms,GX,GY,GZ,AX,AY,AZ\n'
  rawData.frames.forEach(frame => {
    csv += `${frame.t},${frame.gx},${frame.gy},${frame.gz},${frame.ax},${frame.ay},${frame.az}\n`
  })
  return csv
}

/**
 * 格式化时长 (秒 → 分:秒)
 */
function formatDuration(seconds) {
  const min = Math.floor(seconds / 60)
  const sec = seconds % 60
  return `${min}:${String(sec).padStart(2, '0')}`
}

/**
 * 通用文件导出：弹出菜单让用户选择导出方式
 * 依次尝试: 保存到手机 → 转发 → 复制到剪贴板
 * @param {string} csvContent - CSV 字符串
 * @param {string} fileName - 文件名 (不含路径)
 */
function exportFile(csvContent, fileName) {
  const filePath = `${wx.env.USER_DATA_PATH}/${fileName}`
  const fs = wx.getFileSystemManager()

  // 先写入本地
  try {
    fs.writeFileSync(filePath, csvContent, 'utf8')
  } catch (err) {
    console.error('写入文件失败:', err)
    // 直接走剪贴板兜底
    _copyToClipboard(csvContent)
    return
  }

  wx.showActionSheet({
    itemList: ['保存到手机', '转发给微信好友', '复制到剪贴板'],
    success: (res) => {
      if (res.tapIndex === 0) {
        _saveToDevice(filePath, fileName, csvContent)
      } else if (res.tapIndex === 1) {
        _shareFile(filePath, fileName, csvContent)
      } else if (res.tapIndex === 2) {
        _copyToClipboard(csvContent)
      }
    },
    fail: () => {
      // 用户取消
    }
  })
}

function _saveToDevice(filePath, fileName, csvContent) {
  // wx.saveFileToDisk 需要用户选择保存位置 (微信 >= 2.24.7, iOS不支持)
  if (wx.saveFileToDisk) {
    wx.saveFileToDisk({
      filePath: filePath,
      success: () => {
        wx.showToast({ title: '已保存到手机', icon: 'success' })
      },
      fail: (err) => {
        console.warn('saveFileToDisk 失败:', err)
        // 兜底: 复制到剪贴板
        _copyToClipboard(csvContent)
      }
    })
  } else {
    wx.showModal({
      title: '当前版本不支持',
      content: '你的微信版本不支持直接保存到手机，已复制数据到剪贴板，可粘贴到文件中。',
      showCancel: false
    })
    _copyToClipboard(csvContent)
  }
}

function _shareFile(filePath, fileName, csvContent) {
  if (wx.shareFileMessage) {
    wx.shareFileMessage({
      filePath: filePath,
      fileName: fileName,
      success: () => {},
      fail: () => {
        console.warn('shareFileMessage 失败，回退到剪贴板')
        _copyToClipboard(csvContent)
      }
    })
  } else {
    _copyToClipboard(csvContent)
  }
}

function _copyToClipboard(csvContent) {
  wx.setClipboardData({
    data: csvContent,
    success: () => {
      wx.showModal({
        title: '已复制到剪贴板',
        content: '数据已复制，请打开备忘录或文本编辑器粘贴，保存为 .csv 文件即可使用。',
        showCancel: false
      })
    }
  })
}

module.exports = {
  generateSessionId,
  createSession,
  saveSession,
  getSessions,
  getSession,
  deleteSession,
  saveRawData,
  getRawData,
  exportSessionCSV,
  exportRawDataCSV,
  formatDuration,
  exportFile
}
