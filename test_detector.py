import unittest
import ctypes
import sys
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from detector import analyze, features, generate, log_alert, ActivityCapture, publish_activity, scroll_summary
import csv

class NeverFlag:
    def predict(self, rows): return [0]

class DetectorTests(unittest.TestCase):
    def test_scroll_burst_is_displayed_saved_once_then_promoted_to_pattern(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'alerts.csv'
            messages, active = [], set()
            burst = [(i * .01, 'scroll', (0, .125)) for i in range(102)]
            self.assertIsNone(publish_activity(None, burst, active, path, messages.append))
            publish_activity(None, burst, active, path, messages.append)
            self.assertEqual(len(messages), 1)
            self.assertIn('Scroll activity received', messages[0])
            repeated = [(i * .5, 'scroll', (0, .125 if (i // 4) % 2 else -.125)) for i in range(20)]
            self.assertIn('back-and-forth', publish_activity(None, repeated, active, path, messages.append))
            self.assertEqual(len(messages), 2)
            with path.open(encoding='utf-8', newline='') as f: rows = list(csv.DictReader(f))
            self.assertEqual(rows[0]['status'], 'activity observed')
            self.assertEqual(rows[1]['status'], 'pattern observed - needs review')
            publish_activity(None, [], active, path, messages.append)
            publish_activity(None, burst, active, path, messages.append)
            self.assertEqual(len(messages), 3)

    def test_activity_is_displayed_even_when_file_cannot_be_saved(self):
        with TemporaryDirectory() as folder:
            messages = []
            publish_activity(None, [(0, 'scroll', (0, 1))], set(), Path(folder), messages.append)
            self.assertIn('Scroll activity received', messages[0])
            self.assertIn('SAVE FAILED', messages[1])

    def test_scroll_axes_do_not_create_false_direction_changes(self):
        events = [(i*.01, 'scroll', (0, .125) if i%2 else (-.125, 0)) for i in range(100)]
        summary = scroll_summary(events)
        self.assertEqual(summary['vertical_reversals'], 0)
        self.assertEqual(summary['horizontal_reversals'], 0)
        self.assertIsNone(analyze(None, events))

    @unittest.skipUnless(sys.platform == 'win32', 'Windows hook integration')
    def test_pynput_native_hook_preserves_small_deltas_without_duplicates(self):
        from pynput import mouse
        capture = ActivityCapture()
        duplicate_callbacks = []
        listener = mouse.Listener(win32_event_filter=capture.windows_mouse_event,
                                  on_scroll=lambda *args: duplicate_callbacks.append(args))
        for i in range(40):
            data = listener._MSLLHOOKSTRUCT()
            delta = 15 if i % 2 else -15
            data.mouseData = (delta & 0xffff) << 16
            with patch('detector.time.monotonic', return_value=i * .2):
                listener._handle_message(0, 0x020A, ctypes.addressof(data))
        self.assertEqual(len(capture.events), 40)
        self.assertEqual(capture.totals['scroll_up'], 20)
        self.assertEqual(capture.totals['scroll_down'], 20)
        self.assertEqual(duplicate_callbacks, [])
        self.assertIn('back-and-forth scrolling', analyze(None, list(capture.events)))

    def test_small_windows_scroll_deltas_preserve_both_axes_and_signs(self):
        c = ActivityCapture()
        expected = []
        for msg in (0x020A, 0x020E):
            for delta in (1, -1, 15, -15, 119, -119, 120, -120, 240, -240):
                data = SimpleNamespace(mouseData=(delta & 0xffff) << 16)
                self.assertFalse(c.windows_mouse_event(msg, data))
                expected.append((0, delta / 120) if msg == 0x020A else (delta / 120, 0))
        events, totals = c.snapshot()
        self.assertEqual([e[2] for e in events], expected)
        self.assertEqual(totals['scroll'], 20)
        self.assertEqual(totals['scroll_up'], 5)
        self.assertEqual(totals['scroll_down'], 5)
        self.assertEqual(totals['scroll_sideways'], 10)
        self.assertTrue(c.windows_mouse_event(0x0200, SimpleNamespace()))
        c.windows_mouse_event(0x020A, SimpleNamespace(mouseData=0))
        self.assertEqual(c.snapshot()[1]['scroll'], 20)

    def test_manual_up_down_scroll_with_uneven_timing_and_mixed_inputs(self):
        times = [0,.1,.3,.8,1.2,1.3,2,2.7,2.8,3.2,3.9,4.6,5.1,5.4]
        events = [(t,'scroll',(0,1 if i%2 else -1)) for i,t in enumerate(times)]
        events += [(1,'key','x'),(2,'click',None),(3,'move',(60,80))]
        self.assertIn('back-and-forth scrolling', analyze(NeverFlag(),events))

    def test_regular_click_scroll_key_and_mouse(self):
        for kind,value,expected in [('click',lambda i:None,'regular clicking'),
                                    ('scroll',lambda i:(0,1),'regular scrolling'),
                                    ('key',lambda i:'a','repeated key events'),
                                    ('move',lambda i:(20 if i%2 else 80,30),'mouse movement')]:
            with self.subTest(kind=kind):
                events=[(i*.2,kind,value(i)) for i in range(40)]
                self.assertIn(expected,analyze(NeverFlag(),events))

    def test_short_input_idle_and_one_direction_mouse_not_flagged(self):
        self.assertIsNone(analyze(None,[]))
        self.assertIsNone(analyze(None,[(i*.02,'scroll',(0,1)) for i in range(20)]))
        self.assertIsNone(analyze(None,[(i*.2,'move',(i*10,0)) for i in range(40)]))
        self.assertIsNone(analyze(None,[(i*.2,'key',i) for i in range(40)]))

    def test_capture_preserves_scroll_direction_and_expires_old_input(self):
        c=ActivityCapture()
        c.events.append((0,'key','private'))
        c.add('scroll',(0,1)); c.add('scroll',(0,-1))
        events,totals=c.snapshot()
        self.assertEqual([e[2] for e in events],[(0,1),(0,-1)])
        self.assertEqual(totals['scroll_up'],1)
        self.assertEqual(totals['scroll_down'],1)

    def test_alert_output(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/'alerts.csv'
            log_alert('regular clicking',path)
            log_alert('regular scrolling',path)
            text=path.read_text(encoding='utf-8')
            self.assertEqual(text.count('time_utc'),1)
            self.assertIn('pattern rules v2',text)
            self.assertEqual(len(text.splitlines()),3)

if __name__=='__main__': unittest.main()
