const storage = require('../../utils/storage')
const config = require('../../utils/config')

Page({
  data: {
    session: null,
    dateStr: '',
    durationStr: '',
    expandedIndex: -1
  },

  onLoad(options) {
    const sessionId = options.sessionId
    if (!sessionId) return

    const session = storage.getSession(sessionId)
    if (!session) return

    // 格式化每拍时间 + v1.1 生成评价文字
    session.hits = session.hits.map(hit => {
      const t = new Date(hit.timestamp)
      return {
        ...hit,
        timeStr: `${String(t.getHours()).padStart(2, '0')}:${String(t.getMinutes()).padStart(2, '0')}:${String(t.getSeconds()).padStart(2, '0')}`,
        // v1.1 兼容旧数据
        axialRotationRatio: hit.axialRotationRatio || 0,
        peakAxialRotation: hit.peakAxialRotation || 0,
        // v1.2 掉拍头
        dropScore: hit.dropScore || 0,
        dropAngleDeg: hit.dropAngleDeg != null ? hit.dropAngleDeg : 90,
        // v1.1 评价文字
        axialLabel: hit.axialRotationRatio != null ? `${hit.axialRotationRatio || 0}%` : '--',
        dropLabel: hit.dropScore != null ? `${hit.dropScore || 0}%` : '--',
        detailFeedback: this._getDetailFeedback(hit)
      }
    })

    const date = new Date(session.startTime)
    const dateStr = `${date.getFullYear()}年${date.getMonth() + 1}月${date.getDate()}日 ${String(date.getHours()).padStart(2, '0')}:${String(date.getMinutes()).padStart(2, '0')}`

    this.setData({
      session,
      dateStr,
      durationStr: storage.formatDuration(session.duration)
    })

    this._sessionId = sessionId
  },

  toggleExpand(e) {
    const idx = e.currentTarget.dataset.index
    this.setData({
      expandedIndex: this.data.expandedIndex === idx ? -1 : idx
    })
  },

  _getDetailFeedback(hit) {
    const lines = []

    // v1.2 掉拍头评价
    const ds = hit.dropScore || 0
    if (ds >= config.DROP_SCORE_GOOD) {
      lines.push('✅ 掉拍头充分，拍头下垂到位')
    } else if (ds >= config.DROP_SCORE_FAIR) {
      lines.push('💡 掉拍头一般，可以再放松一些')
    } else if (ds > 0) {
      lines.push('⚠️ 掉拍头不足，发力前请先放松拍头下垂')
    }

    // 长轴旋转评价
    const ratio = hit.axialRotationRatio || 0
    if (ratio < config.AXIAL_ROTATION_WEAK) {
      lines.push('⚠️ 旋转发力几乎缺失，动作偏向推拍')
    } else if (ratio < config.AXIAL_ROTATION_FAIR) {
      lines.push('💡 有一定旋转发力，但占比不高')
    } else if (ratio < config.AXIAL_ROTATION_GOOD) {
      lines.push('✅ 旋转发力良好')
    } else {
      lines.push('✅ 旋转发力占比很高')
    }

    return lines.join('\n')
  },

  exportCSV() {
    const session = this.data.session
    if (!session) return

    const csv = storage.exportSessionCSV(session)
    storage.exportFile(csv, `practice_${this._sessionId}.csv`)
  }
})
