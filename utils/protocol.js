const config = require('./config')

/**
 * 解析 16 字节数据帧
 * @param {ArrayBuffer} buffer - 原始数据
 * @returns {Object|null} 解析后的数据对象，校验失败返回 null
 */
function parseFrame(buffer) {
  if (!buffer || buffer.byteLength < config.FRAME_LENGTH) {
    return null
  }

  const view = new DataView(buffer)

  // 验证帧头
  if (view.getUint8(0) !== config.FRAME_HEADER_1 || view.getUint8(1) !== config.FRAME_HEADER_2) {
    return null
  }

  // 验证数据长度字段
  if (view.getUint8(2) !== config.FRAME_DATA_LENGTH) {
    return null
  }

  // 校验和验证: frame[2] 到 frame[14] 累加
  let checksum = 0
  for (let i = 2; i <= 14; i++) {
    checksum = (checksum + view.getUint8(i)) & 0xFF
  }
  if (checksum !== view.getUint8(15)) {
    return null
  }

  // 解析 6 轴原始数据 (Big-Endian int16)
  const raw = {
    gx: view.getInt16(3, false),
    gy: view.getInt16(5, false),
    gz: view.getInt16(7, false),
    ax: view.getInt16(9, false),
    ay: view.getInt16(11, false),
    az: view.getInt16(13, false)
  }

  return raw
}

/**
 * 将原始数据转换为物理量
 * @param {Object} raw - 原始 int16 数据
 * @returns {Object} 物理量数据
 */
function convertToPhysical(raw) {
  return {
    // 陀螺仪 (rad/s)
    omega_x: raw.gx * config.GYRO_SENSITIVITY * config.DEG_TO_RAD,
    omega_y: raw.gy * config.GYRO_SENSITIVITY * config.DEG_TO_RAD,
    omega_z: raw.gz * config.GYRO_SENSITIVITY * config.DEG_TO_RAD,
    // 陀螺仪 (dps)
    gyro_x_dps: raw.gx * config.GYRO_SENSITIVITY,
    gyro_y_dps: raw.gy * config.GYRO_SENSITIVITY,
    gyro_z_dps: raw.gz * config.GYRO_SENSITIVITY,
    // 加速度计 (g)
    accel_x_g: raw.ax * config.ACCEL_SENSITIVITY,
    accel_y_g: raw.ay * config.ACCEL_SENSITIVITY,
    accel_z_g: raw.az * config.ACCEL_SENSITIVITY
  }
}

/**
 * 检测陀螺仪是否饱和
 * @param {Object} raw - 原始数据
 * @returns {boolean}
 */
function isGyroSaturated(raw) {
  return Math.abs(raw.gy) > config.GYRO_SATURATION_RAW ||
         Math.abs(raw.gz) > config.GYRO_SATURATION_RAW
}

function checksumMatches(bytes, offset, length) {
  let checksum = 0
  for (let i = offset + 2; i < offset + length - 1; i++) {
    checksum = (checksum + bytes[i]) & 0xFF
  }
  return checksum === bytes[offset + length - 1]
}

function looksLikeFrameBoundary(bytes, index) {
  if (index >= bytes.length) return true
  return bytes[index] === config.FRAME_HEADER_1 && bytes[index + 1] === config.FRAME_HEADER_2
}

function getFrameLength(bytes, offset) {
  if (offset + 3 > bytes.length) return null

  const frameType = bytes[offset + 2]
  if (frameType === config.FRAME_DATA_LENGTH) {
    return config.FRAME_LENGTH
  }

  if (frameType === 0xA0) {
    return 10
  }

  if (frameType === 0xA2) {
    return 6
  }

  if (frameType === 0xA1) {
    if (offset + 6 > bytes.length) return null
    const sampleCount = bytes[offset + 5]
    if (sampleCount < 1 || sampleCount > 32) return -1

    const lengthWithChecksum = 7 + sampleCount * 12
    const lengthWithoutChecksum = 6 + sampleCount * 12

    if (offset + lengthWithChecksum <= bytes.length) {
      if (checksumMatches(bytes, offset, lengthWithChecksum)) {
        return lengthWithChecksum
      }
      if (
        offset + lengthWithoutChecksum <= bytes.length &&
        looksLikeFrameBoundary(bytes, offset + lengthWithoutChecksum)
      ) {
        return lengthWithoutChecksum
      }
      return lengthWithChecksum
    }

    if (offset + lengthWithoutChecksum <= bytes.length) {
      return lengthWithoutChecksum
    }

    return null
  }

  return -1
}

/**
 * 处理 BLE 接收的数据缓冲区，可能包含多个帧或不完整帧
 * @param {ArrayBuffer} buffer - BLE 通知数据
 * @param {ArrayBuffer} [residual] - 上一次未处理完的残留数据
 * @returns {Object} { frames: Array, residual: ArrayBuffer }
 */
function processBuffer(buffer, residual) {
  let data
  if (residual && residual.byteLength > 0) {
    const combined = new Uint8Array(residual.byteLength + buffer.byteLength)
    combined.set(new Uint8Array(residual), 0)
    combined.set(new Uint8Array(buffer), residual.byteLength)
    data = combined.buffer
  } else {
    data = buffer
  }

  const frames = []
  const bytes = new Uint8Array(data)
  let offset = 0

  while (offset < bytes.length) {
    if (offset + 2 > bytes.length) {
      if (bytes[offset] === config.FRAME_HEADER_1) break
      offset++
      continue
    }

    if (bytes[offset] !== config.FRAME_HEADER_1 || bytes[offset + 1] !== config.FRAME_HEADER_2) {
      offset++
      continue
    }

    const frameLength = getFrameLength(bytes, offset)
    if (frameLength === null) {
      break
    }
    if (frameLength < 0) {
      offset++
      continue
    }
    if (offset + frameLength > bytes.length) {
      break
    }

    const frameType = bytes[offset + 2]
    if (frameType === config.FRAME_DATA_LENGTH) {
      const frameBuffer = data.slice(offset, offset + config.FRAME_LENGTH)
      const parsed = parseFrame(frameBuffer)
      if (parsed) {
        frames.push(parsed)
      }
    }

    offset += frameLength
  }

  const newResidual = offset < bytes.length ? data.slice(offset) : new ArrayBuffer(0)
  return { frames, residual: newResidual }
}

module.exports = {
  parseFrame,
  convertToPhysical,
  isGyroSaturated,
  processBuffer
}
