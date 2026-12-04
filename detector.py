from __future__ import annotations
import argparse
import csv
import ctypes
import math
import random
import statistics
import threading
import time
from collections import Counter, deque
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
MODEL = ROOT / 'prototype-model.joblib'
WINDOW = 30


def features(events):
    groups = {kind: [e for e in events if e[1] == kind] for kind in ('key', 'click', 'scroll', 'move')}
    def regularity(group):
        gaps = [b[0] - a[0] for a, b in zip(group, group[1:]) if b[0] > a[0]]
        if len(gaps) < 4 or statistics.mean(gaps) == 0:
            return 1.0
        return min(statistics.pstdev(gaps) / statistics.mean(gaps), 3.0)
    keys = groups['key']
    repeats = sum(a[2] == b[2] for a, b in zip(keys, keys[1:])) / max(len(keys) - 1, 1)
    # Mouse coordinates stay in memory; only coarse direction diversity is computed.
    moves = groups['move']
    directions = []
    for a, b in zip(moves, moves[1:]):
        dx, dy = b[2][0] - a[2][0], b[2][1] - a[2][1]
        if dx or dy:
            directions.append(round(math.atan2(dy, dx) * 4 / math.pi) % 8)
    diversity = len(set(directions)) / 8
    return [len(keys), repeats, regularity(keys), len(groups['click']), regularity(groups['click']),
            len(groups['scroll']), regularity(groups['scroll']), len(moves), diversity]


def generate(seed, label):
    rng = random.Random(seed)
    events = []
    if label == 0:
        for kind, n in [('key', rng.randint(10, 80)), ('click', rng.randint(2, 18)),
                        ('scroll', rng.randint(0, 15)), ('move', rng.randint(10, 100))]:
            for _ in range(n):
                value = rng.randint(0, 30) if kind == 'key' else ((rng.randrange(1000), rng.randrange(700)) if kind == 'move' else None)
                events.append((rng.uniform(0, WINDOW), kind, value))
    else:
        kind = rng.choice(['key', 'click', 'scroll', 'move'])
        n = rng.randint(30, 110)
        interval = rng.uniform(.12, .7)
        for i in range(n):
            t = i * interval
            if t >= WINDOW:
                break
            value = 1 if kind == 'key' else ((i % 2, 0) if kind == 'move' else None)
            events.append((t, kind, value))
    return sorted(events)


def real_mouse_windows(root):
    windows = []
    for path in sorted(root.rglob('*')):
        if not path.is_file():
            continue
        events = []
        try:
            with path.open(newline='', encoding='utf-8') as f:
                for row in csv.DictReader(f):
                    t = float(row['record timestamp'])
                    if events and t - events[0][0] >= WINDOW:
                        if len(events) >= 10: windows.append(features(events))
                        events = []
                        if len(windows) >= 1000: return windows
                    if row['state'] == 'Move':
                        events.append((t, 'move', (int(float(row['x'])), int(float(row['y'])))))
        except (OSError, ValueError, KeyError, UnicodeError):
            continue
    return windows


def train(data_root=None):
    import joblib
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.metrics import classification_report
    # shortcut: synthetic samples cannot represent actual workers or devices; replace with labeled field data before use.
    x = [features(generate(i, i % 2)) for i in range(1200)]
    y = [i % 2 for i in range(1200)]
    model = RandomForestClassifier(n_estimators=100, random_state=17, class_weight='balanced', n_jobs=-1)
    real = real_mouse_windows(data_root) if data_root else []
    if data_root and not real: raise ValueError('No usable mouse windows found in the dataset.')
    print(f'Using {len(real)} real mouse windows from Balabit as ordinary examples.')
    model.fit(x[:1000] + real, y[:1000] + [0] * len(real))
    print('Prototype evaluation on synthetic examples only:')
    print(classification_report(y[1000:], model.predict(x[1000:]), target_names=['ordinary simulation', 'repetitive simulation'], zero_division=0))
    joblib.dump(model, MODEL)
    return model


def scroll_summary(events):
    scrolls = sorted((e for e in events if e[1] == 'scroll' and isinstance(e[2], tuple) and any(e[2])), key=lambda e: e[0])
    reversals = []
    for axis in (0, 1):
        values = [e[2][axis] for e in scrolls if e[2][axis]]
        reversals.append(sum(a * b < 0 for a, b in zip(values, values[1:])))
    return {'count': len(scrolls), 'duration': scrolls[-1][0] - scrolls[0][0] if scrolls else 0,
            'horizontal_reversals': reversals[0], 'vertical_reversals': reversals[1]}


def analyze(model, events, settings=None):
    settings = settings or {}
    events = sorted(events, key=lambda event: event[0])
    groups = {kind: [e for e in events if e[1] == kind] for kind in ('key', 'click', 'scroll', 'move')}
    def enough(group, count=12):
        return len(group) >= count and group[-1][0] - group[0][0] >= settings.get('minimum_seconds', 3)
    def regular(group):
        gaps = [b[0] - a[0] for a, b in zip(group, group[1:])]
        return bool(gaps) and statistics.mean(gaps) > 0 and statistics.pstdev(gaps) / statistics.mean(gaps) <= .35
    def reversals(values):
        return sum(a * b < 0 for a, b in zip(values, values[1:]))
    reasons = []
    keys = groups['key']
    if enough(keys):
        repeat = sum(a[2] == b[2] for a, b in zip(keys, keys[1:])) / (len(keys) - 1)
        if repeat >= .8: reasons.append('repeated key events')
    if enough(groups['click']) and regular(groups['click']): reasons.append('regular clicking')
    scrolls = groups['scroll']
    if enough(scrolls):
        summary = scroll_summary(scrolls)
        # Count each axis separately: sideways drift must not create vertical reversals.
        if max(summary['horizontal_reversals'], summary['vertical_reversals']) >= settings.get('scroll_reversals', 3): reasons.append('repeated back-and-forth scrolling')
        elif regular(scrolls): reasons.append('regular scrolling')
    moves = groups['move']
    if enough(moves, 30):
        points = [e[2] for e in moves]
        dx = [b[0] - a[0] for a, b in zip(points, points[1:]) if b[0] != a[0]]
        dy = [b[1] - a[1] for a, b in zip(points, points[1:]) if b[1] != a[1]]
        width = max(p[0] for p in points) - min(p[0] for p in points)
        height = max(p[1] for p in points) - min(p[1] for p in points)
        narrow = min(width, height) <= max(8, max(width, height) * .1)
        if max(width, height) > 0 and (narrow or max(width, height) <= 160) and max(reversals(dx), reversals(dy)) >= 8:
            reasons.append('repeated back-and-forth mouse movement')
    # The research model is advisory; it must not veto an observed repetitive pattern.
    return '; '.join(reasons) or None


def log_alert(reason, destination, status='pattern observed - needs review'):
    new = not destination.exists() or destination.stat().st_size == 0
    with destination.open('a', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        if new: writer.writerow(['time_utc', 'window_seconds', 'status', 'observed_pattern', 'model'])
        writer.writerow([datetime.now(timezone.utc).isoformat(), WINDOW, status, reason, 'pattern rules v2' if status != 'activity observed' else 'input observation'])
    print('Activity record:', reason, flush=True)


def publish_activity(model, sample, active, destination, message):
    reason = analyze(model, sample)
    current = set(reason.split('; ')) if reason else set()
    if scroll_summary(sample)['count']:
        current.add('Scroll activity received (observation, not a repetition alert)')
    for item in sorted(current - active):
        message(item)
        try:
            log_alert(item, destination, 'activity observed' if item.startswith('Scroll activity received') else 'pattern observed - needs review')
        except OSError as exc:
            message('ALERT SAVE FAILED: ' + str(exc))
    active.clear()
    active.update(current)
    return reason


class ActivityCapture:
    def __init__(self):
        self.events = deque(maxlen=50000)
        self.totals = Counter()
        self.lock = threading.Lock()
        self.last_move = 0.0
        self.listeners = []

    def add(self, kind, value=None):
        if kind == 'scroll' and not any(value): return
        now = time.monotonic()
        with self.lock:
            if kind == 'move':
                if now - self.last_move < .05: return
                self.last_move = now
            self.events.append((now, kind, value))
            self.totals[kind] += 1
            if kind == 'scroll':
                self.totals['scroll_up' if value[1] > 0 else 'scroll_down' if value[1] < 0 else 'scroll_sideways'] += 1

    def windows_mouse_event(self, msg, data):
        if msg not in (0x020A, 0x020E): return True
        # Preserve sub-notch touchpad deltas before pynput's integer division loses them.
        delta = ctypes.c_short((data.mouseData >> 16) & 0xffff).value / 120.0
        self.add('scroll', (0, delta) if msg == 0x020A else (delta, 0))
        # Skip only pynput's duplicate callback, not delivery to other applications.
        return False

    def start(self):
        from pynput import keyboard, mouse
        if self.listeners: self.stop()
        self.listeners = [
            keyboard.Listener(on_press=lambda key: self.add('key', key)),
            mouse.Listener(on_move=lambda x,y: self.add('move', (x,y)),
                           on_click=lambda x,y,button,pressed: self.add('click') if pressed else None,
                           on_scroll=lambda x,y,dx,dy: self.add('scroll', (dx,dy)),
                           win32_event_filter=self.windows_mouse_event)]
        try:
            for listener in self.listeners:
                listener.start()
                with listener._condition:
                    if not listener._condition.wait_for(lambda: listener._ready, timeout=3):
                        raise RuntimeError('Input listener did not start within 3 seconds.')
        except Exception:
            self.stop()
            raise

    def stop(self):
        for listener in self.listeners: listener.stop()
        for listener in self.listeners:
            try: listener.join(timeout=2)
            except Exception: pass
        self.listeners = []
        with self.lock: self.events.clear()

    def snapshot(self):
        with self.lock:
            cutoff = time.monotonic() - WINDOW
            while self.events and self.events[0][0] < cutoff: self.events.popleft()
            return list(self.events), dict(self.totals)

    def healthy(self):
        return len(self.listeners) == 2 and all(l.is_alive() for l in self.listeners)


def monitor(model, destination):
    import json
    import tkinter as tk
    from tkinter import ttk
    root = tk.Tk()
    root.title('Activity Pattern Detector — live local monitoring')
    root.geometry('840x600')
    root.minsize(720, 530)
    panel = ttk.Frame(root, padding=20)
    panel.pack(fill='both', expand=True)
    ttk.Label(panel, text='Activity Pattern Detector', font=('Segoe UI', 20, 'bold')).pack(anchor='w')
    ttk.Label(panel, text='Observed repetition is not proof of fake work. Local monitoring only.').pack(anchor='w', pady=5)
    state = tk.StringVar(value='Starting input listeners…')
    ttk.Label(panel, textvariable=state, font=('Segoe UI', 12, 'bold')).pack(anchor='w', pady=6)
    counts = tk.StringVar()
    ttk.Label(panel, textvariable=counts, font=('Consolas', 12), justify='left').pack(anchor='w', pady=8)
    result = tk.StringVar(value='Waiting for activity…')
    ttk.Label(panel, textvariable=result, wraplength=770).pack(anchor='w', pady=8)
    score = tk.StringVar()
    ttk.Label(panel, textvariable=score, wraplength=770).pack(anchor='w')
    ttk.Label(panel, text='Recent activity and alerts (observations are not proof of fake work):').pack(anchor='w', pady=(16, 4))
    history = tk.Text(panel, height=8, wrap='word', state='disabled')
    history.pack(fill='both', expand=True)
    ttk.Label(panel, text=f'Alerts: {destination}', wraplength=770).pack(anchor='w', pady=6)
    capture = ActivityCapture()
    active = set()
    last_model = [0.0]
    paused = [False]
    status_path = ROOT / 'live-status.json'

    def message(text):
        history.configure(state='normal')
        history.insert('end', datetime.now().strftime('%H:%M:%S') + '  ' + text + '\n')
        history.see('end')
        history.configure(state='disabled')

    if destination.exists():
        try:
            with destination.open(newline='', encoding='utf-8') as saved:
                rows = list(deque(csv.DictReader(saved), maxlen=100))
            history.configure(state='normal')
            for row in rows:
                timestamp = datetime.fromisoformat(row['time_utc']).astimezone().strftime('%H:%M:%S')
                history.insert('end', timestamp + '  ' + row['observed_pattern'] + '\n')
            history.see('end')
            history.configure(state='disabled')
        except (OSError, ValueError, KeyError) as exc:
            message('Could not restore saved history: ' + str(exc))

    def toggle():
        if paused[0]:
            try:
                capture.start()
                paused[0] = False
                button.configure(text='Pause monitoring')
            except Exception as exc: message('Could not start: ' + str(exc))
        else:
            capture.stop()
            paused[0] = True
            active.clear()
            button.configure(text='Resume monitoring')
            state.set('PAUSED — input is not being monitored')

    def close():
        capture.stop()
        try: status_path.write_text(json.dumps({'state':'stopped'}), encoding='utf-8')
        except OSError: pass
        root.destroy()

    controls = ttk.Frame(panel)
    controls.pack(fill='x', pady=8)
    button = ttk.Button(controls, text='Pause monitoring', command=toggle)
    button.pack(side='left')
    ttk.Button(controls, text='Stop and close', command=close).pack(side='right')
    root.protocol('WM_DELETE_WINDOW', close)

    def refresh():
        if not paused[0]:
            if not capture.healthy():
                message('INPUT LISTENER ERROR: monitoring stopped. Resume to retry.')
                toggle()
            else:
                sample, total = capture.snapshot()
                recent = Counter(e[1] for e in sample)
                state.set('ON — input listeners connected; rolling 30-second window')
                counts.set('Received since start:  ' + '  '.join(f'{k}: {total.get(k,0)}' for k in ('key','click','scroll','move')) +
                           '\nScroll directions: up {0} / down {1} / sideways {2}'.format(total.get('scroll_up',0),total.get('scroll_down',0),total.get('scroll_sideways',0)) +
                           '\nLast 30 seconds:       ' + '  '.join(f'{k}: {recent[k]}' for k in ('key','click','scroll','move')))
                reason = publish_activity(model, sample, active, destination, message)
                current = set(reason.split('; ')) if reason else set()
                summary = scroll_summary(sample)
                detail = ('\nScroll window: {count} events / {duration:.1f}s / up-down reversals: {vertical_reversals} / sideways reversals: {horizontal_reversals}').format(**summary)
                result.set(('PATTERN OBSERVED: ' + reason if reason else 'No repetitive pattern detected. Received scrolling is recorded below as activity.') + detail)
                if time.monotonic() - last_model[0] >= 2:
                    last_model[0] = time.monotonic()
                    if model is not None and len(sample) >= 10:
                        try:
                            prediction = int(model.predict([features(sample)])[0])
                            score.set('Experimental model: ' + ('resembles repetitive training samples' if prediction else 'does not resemble repetitive training samples') + '. Advisory only; it does not suppress pattern alerts.')
                        except Exception as exc: score.set('Model unavailable: ' + str(exc))
                    else: score.set('Experimental model: waiting for enough events or model unavailable. Pattern checks remain enabled.')
                try:
                    status_path.write_text(json.dumps({'state':'running', 'updated_utc':datetime.now(timezone.utc).isoformat(), 'totals':total, 'recent':dict(recent), 'patterns':sorted(current), 'scroll_window':summary}), encoding='utf-8')
                except OSError as exc: message('Status save failed: ' + str(exc))
        root.after(250, refresh)

    try:
        capture.start()
    except Exception as exc:
        paused[0] = True
        button.configure(text='Resume monitoring')
        state.set('Could not start input listeners')
        message(str(exc))
    root.after(250, refresh)
    root.mainloop()


def main():
    import joblib
    parser = argparse.ArgumentParser(description='Visible experimental activity-pattern detector')
    parser.add_argument('--train', action='store_true', help='Train the demonstration model')
    parser.add_argument('--balabit', type=Path, help='Path to Balabit training_files')
    parser.add_argument('--demo', action='store_true', help='Run on generated sample activity')
    parser.add_argument('--alerts', type=Path, default=ROOT / 'alerts.csv')
    args = parser.parse_args()
    if args.train: train(args.balabit); return
    try:
        model = joblib.load(MODEL) if MODEL.exists() else None
    except Exception as exc:
        print('Experimental model could not load:', exc)
        model = None
    if args.demo:
        for seed in (3, 4, 5, 6):
            print(f'Synthetic sample {seed}: {analyze(model, generate(seed, seed % 2)) or "no alert"}')
    else: monitor(model, args.alerts)

if __name__ == '__main__': main()
