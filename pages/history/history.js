const storage = require('../../utils/storage')

Page({
  data: {
    sessions: []
  },

  onShow() {
    this._loadSessions()
  },

  _loadSessions() {
    const sessions = storage.getSessions()
    const formatted = sessions.map(s => {
      const date = new Date(s.startTime)
      return {
        ...s,
        dateStr: this._formatDate(date),
        durationStr: storage.formatDuration(s.duration)
      }
    })
    this.setData({ sessions: formatted })
  },

  _formatDate(date) {
    const month = date.getMonth() + 1
    const day = date.getDate()
    const hours = String(date.getHours()).padStart(2, '0')
    const minutes = String(date.getMinutes()).padStart(2, '0')
    return `${month}月${day}日 ${hours}:${minutes}`
  },

  viewDetail(e) {
    const sessionId = e.currentTarget.dataset.sessionId
    wx.navigateTo({
      url: `/pages/detail/detail?sessionId=${sessionId}`
    })
  },

  exportSession(e) {
    const sessionId = e.currentTarget.dataset.sessionId
    const session = storage.getSession(sessionId)
    if (!session) {
      wx.showToast({ title: '记录不存在', icon: 'none' })
      return
    }

    const csv = storage.exportSessionCSV(session)
    storage.exportFile(csv, `practice_${sessionId}.csv`)
  },

  deleteSession(e) {
    const sessionId = e.currentTarget.dataset.sessionId
    wx.showModal({
      title: '删除记录',
      content: '确定删除该练习记录？此操作不可恢复。',
      success: (res) => {
        if (res.confirm) {
          storage.deleteSession(sessionId)
          this._loadSessions()
          wx.showToast({ title: '已删除', icon: 'success' })
        }
      }
    })
  }
})
