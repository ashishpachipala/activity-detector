"""Interactive Windows smoke test. Sends input only while its own test window has focus."""
import ctypes
import json
import time
import tkinter as tk
from pathlib import Path
from pynput import keyboard, mouse
from detector import ActivityCapture, analyze
from pynput._util.win32 import INPUT, INPUT_union, MOUSEINPUT, SendInput

root=tk.Tk()
root.title('Detector self-check — temporary input test')
root.geometry('600x300+100+100')
root.attributes('-topmost',True)
label=tk.Label(root,text='Testing input capture inside this window.\nPlease leave this window focused until the test ends.',font=('Segoe UI',14))
label.pack(expand=True)
root.update()
root.lift(); root.focus_force(); root.update()
user32=ctypes.windll.user32
user32.GetForegroundWindow.restype=ctypes.c_void_p
user32.GetAncestor.argtypes=[ctypes.c_void_p,ctypes.c_uint]
user32.GetAncestor.restype=ctypes.c_void_p
handle=user32.GetAncestor(root.winfo_id(),2)
user32.SetForegroundWindow.argtypes=[ctypes.c_void_p]
user32.SetForegroundWindow(handle)
root.update()
time.sleep(.5)
mc=mouse.Controller(); kc=keyboard.Controller()
capture=ActivityCapture()
results={}
window_deltas=[]
root.bind_all("<MouseWheel>", lambda event: window_deltas.append(event.delta))

def send_fine_scroll(horizontal, delta):
    packet=INPUT(type=INPUT.MOUSE,value=INPUT_union(mi=MOUSEINPUT(
        dwFlags=MOUSEINPUT.HWHEEL if horizontal else MOUSEINPUT.WHEEL, mouseData=delta & 0xffffffff)))
    assert SendInput(1,ctypes.byref(packet),ctypes.sizeof(INPUT))==1
try:
    capture.start()
    for kind in ('scroll','scroll_fine','scroll_horizontal','click','move','key'):
        with capture.lock:
            capture.events.clear()
            capture.totals.clear()
        window_deltas.clear()
        label.config(text=f'Testing {kind} input...\nKeep this test window focused.')
        for i in range(40):
            root.update()
            if user32.GetForegroundWindow()!=handle:
                raise RuntimeError('Test cancelled: test window lost focus. No further input sent.')
            x,y=root.winfo_rootx()+250,root.winfo_rooty()+160
            if kind=='move':
                mc.position=(x+(20 if i%2 else -20),y)
            else:
                mc.position=(x,y)
                if kind=='scroll': mc.scroll(0,1 if i%2 else -1)
                elif kind in ('scroll_fine','scroll_horizontal'):
                    send_fine_scroll(kind=='scroll_horizontal',15 if i%2 else -15)
                elif kind=='click': mc.click(mouse.Button.left)
                else:
                    kc.press('a'); kc.release('a')
            time.sleep(.15)
        root.update(); time.sleep(.2)
        events,totals=capture.snapshot()
        reason=analyze(None,events)
        event_kind='scroll' if kind.startswith('scroll') else kind
        received=sum(e[1]==event_kind for e in events)
        expected={'scroll':'scrolling','click':'clicking','move':'mouse movement','key':'key events'}[event_kind]
        passed=received>=30 and reason is not None and expected in reason
        details={}
        if event_kind=='scroll':
            values=[e[2] for e in events if e[1]=='scroll']
            directions=[v[0] if kind=='scroll_horizontal' else v[1] for v in values]
            passed=passed and received==40 and sum(v>0 for v in directions)==20 and sum(v<0 for v in directions)==20
            if kind=='scroll_fine':
                passed=passed and all(abs(v)==.125 for v in directions) and window_deltas.count(15)==20 and window_deltas.count(-15)==20
            details={'positive':sum(v>0 for v in directions),'negative':sum(v<0 for v in directions),'window_scroll_events':len(window_deltas)}
        results[kind]={'received':received,'reason':reason,'passed':passed,**details}
        print(kind,results[kind],flush=True)
finally:
    capture.stop()
    root.destroy()
Path(__file__).with_name('self-check-results.json').write_text(json.dumps(results,indent=2),encoding='utf-8')
assert len(results)==6 and all(r['passed'] for r in results.values()), results
print('All six Windows input tests passed, including small scroll deltas.')
