# Автокликер: F8 включает/выключает щелчки левой кнопкой (раз в 50 мс).
@aurora.toggle_loop("f8", interval=0.05)
def clicker():
    aurora.click("left", hold=0.01)
