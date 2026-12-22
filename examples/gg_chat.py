# «gg» в чат одной кнопкой.
# F6 -> открыть чат (T), написать gg, отправить (Enter).
# Если в твоей игре чат открывается другой клавишей — поменяй CHAT_KEY.
CHAT_KEY = "t"
TEXT = "gg"


@aurora.on_key("f6")
def say_gg():
    aurora.press(CHAT_KEY)
    aurora.sleep(0.08)
    aurora.type_text(TEXT)
    aurora.press("enter")
