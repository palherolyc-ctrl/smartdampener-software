"""
生成语音播报所需的中文数字音频素材
使用 gTTS (Google Text-to-Speech) 生成 MP3 文件
安装依赖: pip install gtts
"""
import os
from gtts import gTTS

# 输出目录
OUTPUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'audio')
os.makedirs(OUTPUT_DIR, exist_ok=True)

# 需要生成的音频素材
ASSETS = {
    '0': '零',
    '1': '一',
    '2': '二',
    '3': '三',
    '4': '四',
    '5': '五',
    '6': '六',
    '7': '七',
    '8': '八',
    '9': '九',
    'shi': '十',
    'bai': '百',
    'qian': '千',
    'kmh': '公里每小时',
    'mph': '迈',
}

def main():
    for filename, text in ASSETS.items():
        output_path = os.path.join(OUTPUT_DIR, f'{filename}.mp3')
        print(f'生成: {filename}.mp3 ({text})')
        tts = gTTS(text=text, lang='zh-cn', slow=False)
        tts.save(output_path)
    print(f'\n✅ 完成! 共生成 {len(ASSETS)} 个音频文件到 {OUTPUT_DIR}')

if __name__ == '__main__':
    main()
