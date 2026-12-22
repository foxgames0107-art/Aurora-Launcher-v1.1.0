"""Эти импорты нужны только для сборки exe: PyInstaller кладёт в exe лишь те модули, которые видит в коде.
Пользовательские скрипты (scripting.py) выполняются внутри лаунчера и могут делать `import random` и т.п.;
без этого списка в собранном exe такие импорты падали бы с ModuleNotFoundError.
Сторонние пакеты (pyautogui, keyboard, pynput…) в exe не входят: для ввода используй объект `aurora`."""
import base64, collections, colorsys, copy, csv, ctypes, dataclasses, datetime, decimal, enum, fractions  # noqa: F401,E401
import functools, hashlib, itertools, json, math, operator, os, pathlib, queue, random, re, secrets  # noqa: F401,E401
import statistics, string, struct, subprocess, sys, threading, time, traceback, typing, urllib.parse  # noqa: F401,E401
import urllib.request, webbrowser  # noqa: F401,E401
