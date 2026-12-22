# Minecraft: «столб/мост» одной кнопкой F7.
# Прицел вниз -> взять блок под ногами (колёсико) -> прыжок -> поставить блок -> прицел обратно.
# LOOK_DOWN подгони под свою чувствительность мыши: сколько «пикселей» мыши нужно, чтобы смотреть строго вниз.
LOOK_DOWN = 600
aurora.focus_title("Minecraft")          # скрипт срабатывает только когда активно окно с этим текстом в заголовке


@aurora.on_key("f7")
def pillar():
    aurora.mouse_move(0, LOOK_DOWN, steps=6, delay=0.005)
    aurora.click("middle")               # взять блок (креатив)
    aurora.press("space", 0.08)          # прыжок
    aurora.sleep(0.12)
    aurora.click("right")                # поставить блок
    aurora.mouse_move(0, -LOOK_DOWN, steps=6, delay=0.005)
