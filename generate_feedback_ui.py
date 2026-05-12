from PIL import Image, ImageDraw, ImageFont
import os

w, h = 720, 1280
bg = Image.new('RGB', (w, h), '#F8F8F8')
d = ImageDraw.Draw(bg)

# Fonts
try:
    font_path = 'C:/Windows/Fonts/msyh.ttc'
    title_font = ImageFont.truetype(font_path, 160)
    sub_font = ImageFont.truetype(font_path, 40)
    label_font = ImageFont.truetype(font_path, 32)
    body_font = ImageFont.truetype(font_path, 34)
    small_font = ImageFont.truetype(font_path, 28)
except Exception:
    font_path = None
    title_font = ImageFont.load_default()
    sub_font = ImageFont.load_default()
    label_font = ImageFont.load_default()
    body_font = ImageFont.load_default()
    small_font = ImageFont.load_default()

# Card helper
def round_rect(draw, xy, r, fill, outline=None):
    draw.rounded_rectangle(xy, r, fill=fill, outline=outline)

# Status bar
round_rect(d, (30, 30, w-30, 140), 28, '#FFFFFF', '#E8E8E8')
d.text((50, 50), '已连接: ai-thinker', font=body_font, fill='#333333')
d.text((50, 95), '练习时长: 0:34', font=small_font, fill='#666666')

# Speed card
round_rect(d, (30, 170, w-30, 470), 32, '#FFFFFF', '#E8E8E8')
text = '81.2'
if font_path:
    speed_font = ImageFont.truetype(font_path, 160)
else:
    speed_font = title_font

bbox = speed_font.getbbox(text)
text_w = bbox[2] - bbox[0]
text_h = bbox[3] - bbox[1]
d.text(((w-text_w)/2, 220), text, font=speed_font, fill='#1a73e8')
unit = 'km/h'
bbox_u = sub_font.getbbox(unit)
unit_w = bbox_u[2] - bbox_u[0]
unit_h = bbox_u[3] - bbox_u[1]
d.text(((w-unit_w)/2, 420), unit, font=sub_font, fill='#666666')

# Stats card
round_rect(d, (30, 500, w-30, 630), 28, '#FFFFFF', '#E8E8E8')
labels = [('最快', '81.2'), ('平均', '81.2'), ('本次击球', '第 1 拍')]
for i, (lab, val) in enumerate(labels):
    x = 60 + i*220
    d.text((x, 520), lab, font=label_font, fill='#999999')
    d.text((x, 570), val, font=body_font, fill='#333333')
    if i < 2:
        d.rectangle((x+190, 530, x+194, 600), fill='#EEEEEE')

# Feedback card
round_rect(d, (30, 670, w-30, 1080), 32, '#FFFFFF', '#E8E8E8')
d.text((50, 700), '动作反馈', font=body_font, fill='#333333')
round_rect(d, (50, 760, 230, 840), 24, '#E3F2FD', None)
d.text((70, 770), '内旋占比', font=label_font, fill='#1a73e8')
d.text((70, 812), '16%', font=body_font, fill='#1a73e8')

problem = '问题：内旋发力占比较低，启动发力阶段建议以拍框找球。'
solution = '改善建议：改用菜刀式握拍，启动时手腕放松，拍头到高点时感受拍面绕拍柄自然翻转。'

import textwrap
lines1 = textwrap.wrap(problem, width=22)
lines2 = textwrap.wrap(solution, width=22)
py = 860
for line in lines1:
    d.text((50, py), line, font=small_font, fill='#333333')
    py += 42
py += 8
for line in lines2:
    d.text((50, py), line, font=small_font, fill='#333333')
    py += 42

out = 'feedback_ui_demo.png'
bg.save(out)
print(out)
