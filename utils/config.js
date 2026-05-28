// 算法参数集中配置
module.exports = {
  // 旋转半径 R (m) - 等效旋转半径
  DEFAULT_RADIUS: 0.30,

  // 陀螺仪灵敏度 (dps/LSB)
  GYRO_SENSITIVITY: 0.140,

  // 加速度计灵敏度 (g/LSB)
  ACCEL_SENSITIVITY: 0.000488,

  // 陀螺仪量程 (dps)
  GYRO_RANGE: 4000,

  // 陀螺仪饱和检测阈值 (原始值)
  GYRO_SATURATION_RAW: 28000,  // 接近 4000/0.140 ≈ 28571

  // 挥拍启动阈值 (rad/s)
  SWING_START_THRESHOLD: 5,

  // 峰值下降确认比例
  PEAK_DROP_RATIO: 0.40,

  // 挥拍超时 (ms)
  SWING_TIMEOUT: 2000,

  // 去抖冷却时间 (ms)
  COOLDOWN_DURATION: 3000,

  // 最低输出速度 (km/h)
  MIN_OUTPUT_SPEED_KMH: 40,

  // 数据采样周期 (ms)
  SAMPLE_PERIOD: 16,

  // 数据帧相关
  FRAME_HEADER_1: 0xAA,
  FRAME_HEADER_2: 0x55,
  FRAME_LENGTH: 16,
  FRAME_DATA_LENGTH: 0x0C,

  // BLE 默认 UUID（PB-03 出厂默认）
  DEFAULT_SERVICE_UUID: 'FFF0',
  DEFAULT_NOTIFY_UUID: 'FFF1',
  DEFAULT_WRITE_UUID: 'FFF2',

  // 实际设备 UUID（经 Python 上位机验证的正确 UUID）
  ACTUAL_SERVICE_UUID: '55535343-FE7D-4AE5-8FA9-9FAFD205E455',
  ACTUAL_NOTIFY_UUID: '49535343-1E4D-4BD9-BA61-23C647249616',

  // BLE 设备广播名称
  TARGET_DEVICE_NAME: 'ai-thinker',

  // 断线重连
  RECONNECT_MAX_ATTEMPTS: 3,
  RECONNECT_INTERVAL: 2000,

  // v1.1 波形缓冲
  PRE_BUFFER_DURATION: 500,     // ms, 挥拍波形预缓冲窗口
  POST_HIT_DURATION: 200,       // ms, 击球后继续记录时长

  // v1.1 长轴旋转评价阈值
  AXIAL_ROTATION_WEAK: 10,      // %, 低于此值为"极弱"
  AXIAL_ROTATION_FAIR: 25,      // %, 低于此值为"一般"
  AXIAL_ROTATION_GOOD: 45,      // %, 低于此值为"良好"，高于为"强"

  // AI教练 demo：每拍三句轻量反馈
  COACH_MIN_AXIAL_RATIO: 25,     // %, 低于此值提示"拍框先上"
  COACH_MIN_OMEGA_TOTAL: 18,     // rad/s, 低于此值提示"向上发力"
  COACH_MIN_SPEED_KMH: 70,       // km/h, 低于此值提示"向上发力"
  COACH_UNSTABLE_RATIO_RANGE: 20, // 最近3拍内旋占比极差，超过则提示"松握拍"
  COACH_HISTORY_SIZE: 3,

  // v1.2 掉拍头检测（x轴重力投影比）
  DROP_STATIC_WINDOW: 200,      // ms, 挥拍前静态窗口长度
  DROP_SCORE_GOOD: 65,          // %, ≥此值表示充分掉拍头
  DROP_SCORE_FAIR: 45,          // %, ≥此值表示部分掉拍头


  // 单位转换
  MS_TO_KMH: 3.6,
  MS_TO_MPH: 2.237,
  DEG_TO_RAD: Math.PI / 180
}
