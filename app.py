"""Activity Detector: local Windows desktop application."""
import argparse
import csv
import ctypes
import json
import os
import sqlite3
import sys
import tempfile
import time
import tkinter as tk
from collections import Counter, deque
from datetime import datetime, timezone
from pathlib import Path
from tkinter import ttk, filedialog, messagebox
from detector import ActivityCapture, analyze, scroll_summary

VERSION = '1.0.0'
BASE = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
DEFAULTS = {'minimum_seconds': 3, 'scroll_reversals': 3, 'record_scroll': True}

class Store:
    def __init__(self, directory):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / 'activity.sqlite3'
        self.db = sqlite3.connect(self.path)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript('CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, utc TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL, reviewed INTEGER NOT NULL DEFAULT 0); CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);')

    def settings(self):
        values = dict(DEFAULTS)
        for key, value in self.db.execute('SELECT key,value FROM settings'):
            if key in values: values[key] = json.loads(value)
        return values

    def save_settings(self, values):
        if type(values['minimum_seconds']) is not int or not 3 <= values['minimum_seconds'] <= 30:
            raise ValueError('Minimum duration must be between 3 and 30 seconds.')
        if type(values['scroll_reversals']) is not int or not 3 <= values['scroll_reversals'] <= 20:
            raise ValueError('Direction changes must be between 3 and 20.')
        if type(values['record_scroll']) is not bool: raise ValueError('Invalid activity recording setting.')
        with self.db:
            self.db.executemany('INSERT OR REPLACE INTO settings VALUES (?,?)', [(k,json.dumps(values[k])) for k in DEFAULTS])

    def add(self, utc, kind, detail):
        with self.db:
            self.db.execute('INSERT INTO events(utc,kind,detail) VALUES (?,?,?)', (utc,kind,detail))

    def history(self, query='', kind='All', limit=1000):
        return self.db.execute('SELECT id,utc,kind,detail,reviewed FROM events WHERE instr(lower(detail),lower(?))>0 AND (?="All" OR kind=?) ORDER BY id DESC LIMIT ?', (query,kind,kind,limit)).fetchall()

    def review(self, ids):
        with self.db: self.db.executemany('UPDATE events SET reviewed=1 WHERE id=?', [(int(i),) for i in ids])

    def import_legacy(self, path):
        key = 'import:' + str(path.resolve())
        if not path.exists() or self.db.execute('SELECT 1 FROM settings WHERE key=?',(key,)).fetchone(): return 0
        with path.open(newline='',encoding='utf-8-sig') as f: rows=list(csv.DictReader(f))
        with self.db:
            for row in rows:
                utc = datetime.fromisoformat(row['time_utc']).astimezone(timezone.utc).isoformat()
                kind='Activity' if row['status']=='activity observed' else 'Pattern'
                self.db.execute('INSERT INTO events(utc,kind,detail) VALUES (?,?,?)',(utc,kind,row['observed_pattern']))
            self.db.execute('INSERT INTO settings VALUES (?,?)',(key,'true'))
        return len(rows)

    def export(self, path):
        if path.resolve() == self.path.resolve(): raise ValueError('Choose a CSV file, not the application database.')
        temp = path.with_name(path.name + '.tmp')
        with temp.open('w',newline='',encoding='utf-8-sig') as f:
            writer=csv.writer(f); writer.writerow(['id','time_utc','type','description','reviewed'])
            writer.writerows(self.db.execute('SELECT id,utc,kind,detail,reviewed FROM events ORDER BY id'))
        os.replace(temp,path)

class App:
    def __init__(self, root, directory, start=False, capture=None):
        self.root=root; self.store=Store(directory); self.capture=capture or ActivityCapture()
        self.config=self.store.settings(); self.running=False; self.active=set(); self.pending=deque(); self.closed=False
        self.last_flush=0.; self.last_health=0.; self.dirty=True
        root.title('Activity Detector '+VERSION); root.geometry('1040x740'); root.minsize(850,620)
        style=ttk.Style(root); style.theme_use('vista' if 'vista' in style.theme_names() else 'clam')
        style.configure('Title.TLabel',font=('Segoe UI',22,'bold'))
        style.configure('Count.TLabel',font=('Segoe UI',20,'bold'))
        style.configure('Treeview',rowheight=28)
        frame=ttk.Frame(root,padding=20); frame.pack(fill='both',expand=True)
        header=ttk.Frame(frame); header.pack(fill='x')
        ttk.Label(header,text='Activity Detector',style='Title.TLabel').pack(side='left')
        self.toggle_button=ttk.Button(header,text='Start monitoring',command=self.toggle); self.toggle_button.pack(side='right')
        self.state=tk.StringVar(value='Paused — no input collection')
        ttk.Label(frame,textvariable=self.state,font=('Segoe UI',11,'bold')).pack(anchor='w',pady=8)
        ttk.Label(frame,text='Local input patterns • No typed text or screenshots are saved • Patterns require review').pack(anchor='w')
        tabs=ttk.Notebook(frame); tabs.pack(fill='both',expand=True,pady=14)
        live=ttk.Frame(tabs,padding=12); history=ttk.Frame(tabs,padding=12); settings=ttk.Frame(tabs,padding=16)
        tabs.add(live,text=' Live activity '); tabs.add(history,text=' History '); tabs.add(settings,text=' Settings & help ')
        cards=ttk.Frame(live); cards.pack(fill='x')
        self.counts={}
        for col,kind in enumerate(('key','click','scroll','move')):
            card=ttk.LabelFrame(cards,text={'key':'Key events','click':'Clicks','scroll':'Scroll events','move':'Mouse samples'}[kind],padding=12)
            card.grid(row=0,column=col,padx=5,sticky='ew'); cards.columnconfigure(col,weight=1)
            value=tk.StringVar(value='0'); self.counts[kind]=value
            ttk.Label(card,textvariable=value,style='Count.TLabel').pack()
        ttk.Label(live,text='Counts since this launch; mouse movements sampled at most 20 times per second.').pack(anchor='w',pady=8)
        self.diagnostics=tk.StringVar(value='Start monitoring, then use your mouse or touchpad. Counters confirm which inputs arrive.')
        ttk.Label(live,textvariable=self.diagnostics,wraplength=920,justify='left').pack(anchor='w',pady=8)
        self.pattern=tk.StringVar(value='No active patterns')
        ttk.Label(live,textvariable=self.pattern,wraplength=920,font=('Segoe UI',11,'bold')).pack(anchor='w',pady=10)
        ttk.Label(live,text='Recent activity and alerts — newest first').pack(anchor='w',pady=5)
        self.live_tree=self.tree(live)
        search=ttk.Frame(history); search.pack(fill='x',pady=(0,10))
        self.query=tk.StringVar(); self.kind=tk.StringVar(value='All')
        ttk.Label(search,text='Search').pack(side='left'); entry=ttk.Entry(search,textvariable=self.query); entry.pack(side='left',fill='x',expand=True,padx=8)
        ttk.Combobox(search,textvariable=self.kind,values=['All','Pattern','Activity','System'],state='readonly',width=12).pack(side='left')
        ttk.Button(search,text='Search / refresh',command=self.refresh_tables).pack(side='left',padx=8)
        entry.bind('<Return>',lambda e:self.refresh_tables())
        self.history_tree=self.tree(history)
        actions=ttk.Frame(history); actions.pack(fill='x',pady=8)
        ttk.Label(actions,text='Shows up to 1,000 matching records. Export includes all history.').pack(side='left')
        ttk.Button(actions,text='Mark selected reviewed',command=self.review).pack(side='right')
        ttk.Button(actions,text='Export CSV…',command=self.export).pack(side='right',padx=8)
        self.seconds=tk.IntVar(value=self.config['minimum_seconds']); self.reversals=tk.IntVar(value=self.config['scroll_reversals']); self.record=tk.BooleanVar(value=self.config['record_scroll'])
        for row,(label,var,low,high) in enumerate([('Minimum pattern duration (seconds)',self.seconds,3,30),('Scroll direction changes',self.reversals,3,20)]):
            ttk.Label(settings,text=label).grid(row=row,column=0,sticky='w',pady=8)
            ttk.Spinbox(settings,from_=low,to=high,textvariable=var,width=8).grid(row=row,column=1,padx=15)
        ttk.Checkbutton(settings,text='Record ordinary scroll activity as well as patterns',variable=self.record).grid(row=2,column=0,columnspan=2,sticky='w',pady=10)
        ttk.Button(settings,text='Save settings',command=self.save_settings).grid(row=3,column=0,sticky='w',pady=8)
        help_text=('Monitoring is visible and runs only while you start it. Pause or close the app to stop collection.\n\n'
                   'Detection: repeated keys, evenly timed clicks or scrolls, back-and-forth scrolling, and repeated narrow mouse paths. Scroll patterns need 12 events; mouse patterns need 30 samples.\n\n'
                   'Touchpad support depends on the application. If a page moves but scroll counters stay at zero, that gesture path is not captured. No input is not proof of inactivity.\n\n'
                   'This app uses explicit pattern rules. The earlier research model is not used to decide alerts. There is no validated cheating or productivity score.\n\n'
                   'History is stored locally. There is no Muse/Google Sheets connection, cloud upload, hidden service or Windows startup task.')
        ttk.Label(settings,text=help_text,wraplength=760,justify='left').grid(row=4,column=0,columnspan=2,sticky='w',pady=12)
        self.notice=tk.StringVar(value='Ready • '+str(self.store.path))
        ttk.Label(frame,textvariable=self.notice,wraplength=980).pack(anchor='w')
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.report_callback_exception=self.callback_error
        self.refresh_tables()
        if start:self.toggle()
        root.after(250,self.tick)

    def tree(self,parent):
        box=ttk.Frame(parent); box.pack(fill='both',expand=True)
        tree=ttk.Treeview(box,columns=('time','kind','detail','review'),show='headings',selectmode='extended')
        for name,title,width in [('time','Local time',155),('kind','Type',75),('detail','Observed activity',540),('review','Reviewed',75)]:
            tree.heading(name,text=title); tree.column(name,width=width,minwidth=60,stretch=name=='detail')
        bar=ttk.Scrollbar(box,orient='vertical',command=tree.yview); tree.configure(yscrollcommand=bar.set)
        tree.pack(side='left',fill='both',expand=True); bar.pack(side='right',fill='y')
        return tree

    def refresh_tables(self):
        for tree,rows in [(self.live_tree,self.store.history(limit=100)),(self.history_tree,self.store.history(self.query.get(),self.kind.get()))]:
            tree.delete(*tree.get_children())
            for ident,utc,kind,detail,reviewed in rows:
                stamp=datetime.fromisoformat(utc).astimezone().strftime('%d %b %H:%M:%S')
                tree.insert('', 'end',iid=str(ident),values=(stamp,kind,detail,'Yes' if reviewed else ''))
        self.dirty=False

    def record_event(self,kind,detail):
        self.pending.append((datetime.now(timezone.utc).isoformat(),kind,detail))
        self.live_tree.insert('',0,values=(datetime.now().strftime('%d %b %H:%M:%S'),kind,detail+' [saving…]',''))

    def flush(self):
        while self.pending:
            self.store.add(*self.pending[0]); self.pending.popleft(); self.dirty=True
        if self.dirty:self.refresh_tables()

    def toggle(self):
        if self.running:
            self.capture.stop(); self.running=False; self.active.clear()
            self.toggle_button.configure(text='Start monitoring'); self.state.set('Paused — no input collection')
            self.pattern.set('Paused — input buffer cleared'); self.record_event('System','Monitoring paused')
        else:
            try:self.capture.start()
            except Exception as exc:
                self.state.set('Could not start input listeners'); self.notice.set(str(exc)); return
            self.running=True; self.toggle_button.configure(text='Pause monitoring'); self.state.set('Monitoring ON — local input listeners connected')
            self.record_event('System','Monitoring started')

    def tick(self):
        try:
            if self.running:
                if not self.capture.healthy():
                    self.toggle(); self.state.set('Input listener stopped — monitoring paused'); self.record_event('System','Input listener failure; monitoring paused')
                else:
                    sample,total=self.capture.snapshot()
                    for kind,var in self.counts.items():var.set(str(total.get(kind,0)))
                    summary=scroll_summary(sample)
                    self.diagnostics.set(f"Scroll up: {total.get('scroll_up',0)}  |  down: {total.get('scroll_down',0)}  |  sideways: {total.get('scroll_sideways',0)}\nLast 30 seconds: {summary['count']} scroll events across {summary['duration']:.1f}s; vertical reversals: {summary['vertical_reversals']}; horizontal reversals: {summary['horizontal_reversals']}")
                    reason=analyze(None,sample,self.config)
                    patterns=set(reason.split('; ')) if reason else set()
                    current=set(patterns)
                    observation='Scroll activity received'
                    if self.config['record_scroll'] and summary['count']:current.add(observation)
                    for item in sorted(current-self.active):self.record_event('Activity' if item==observation else 'Pattern',item)
                    self.active=current
                    self.pattern.set('Pattern: '+reason if reason else 'No repetitive pattern currently detected')
            if time.monotonic()-self.last_flush>=1:
                self.last_flush=time.monotonic()
                self.flush()
                self.notice.set('All records saved locally • '+str(self.store.path))
        except Exception as exc:
            self.notice.set(f'Error: {exc} • {len(self.pending)} records pending; retrying. Do not close until saved.')
        finally:
            if not self.closed:self.root.after(250,self.tick)

    def callback_error(self,kind,error,tb):
        self.notice.set('Action failed: '+str(error))

    def save_settings(self):
        try:
            values={'minimum_seconds':self.seconds.get(),'scroll_reversals':self.reversals.get(),'record_scroll':self.record.get()}
            self.store.save_settings(values); self.config=values; self.active.clear(); self.notice.set('Settings saved')
        except (ValueError,tk.TclError,sqlite3.Error) as exc:messagebox.showerror('Settings',str(exc),parent=self.root)

    def review(self):
        self.store.review(self.history_tree.selection()); self.refresh_tables()

    def export(self):
        target=filedialog.asksaveasfilename(parent=self.root,title='Export all activity history',defaultextension='.csv',filetypes=[('CSV files','*.csv')])
        if target:
            try:self.flush(); self.store.export(Path(target)); self.notice.set('Export saved: '+target)
            except (OSError,ValueError,sqlite3.Error) as exc:messagebox.showerror('Export failed',str(exc),parent=self.root)

    def close(self):
        self.capture.stop(); self.running=False
        self.state.set('Paused — no input collection'); self.toggle_button.configure(text='Start monitoring')
        try:self.flush()
        except Exception as exc:
            if not messagebox.askyesno('Unsaved records',f'{len(self.pending)} records could not be saved: {exc}\nClose and lose these pending records?',parent=self.root):return
        self.closed=True; self.store.db.close(); self.root.destroy()


def main():
    parser=argparse.ArgumentParser(); parser.add_argument('--start',action='store_true'); parser.add_argument('--smoke-test',type=Path)
    args=parser.parse_args()
    root=tk.Tk(); root.withdraw()
    if args.smoke_test:
        class SampleCapture:
            def start(self):pass
            def stop(self):pass
            def healthy(self):return True
            def snapshot(self):return [(i*.4,'scroll',(0,.125 if i%2 else -.125)) for i in range(30)],{'scroll':30,'scroll_up':15,'scroll_down':15}
        with tempfile.TemporaryDirectory() as folder:
            app=App(root,Path(folder),start=True,capture=SampleCapture())
            def check():
                try:
                    rows=app.store.history(); details=[row[3] for row in rows]
                    assert 'Scroll activity received' in details
                    assert 'repeated back-and-forth scrolling' in details
                    assert len(app.live_tree.get_children())==len(rows)
                    app.toggle(); assert not app.running
                    app.toggle(); assert app.running
                    app.store.export(Path(folder)/'export.csv')
                    args.smoke_test.write_text('PASS: capture -> rules -> database -> history widget; pause/resume and export',encoding='utf-8')
                finally:app.close()
            root.after(1800,check); root.mainloop()
        return
    ctypes.windll.kernel32.CreateMutexW.argtypes=[ctypes.c_void_p,ctypes.c_bool,ctypes.c_wchar_p]
    ctypes.windll.kernel32.CreateMutexW.restype=ctypes.c_void_p
    mutex=ctypes.windll.kernel32.CreateMutexW(None,False,'Local\\ActivityDetectorDesktopApp')
    if not mutex: raise ctypes.WinError()
    if ctypes.windll.kernel32.GetLastError()==183:
        messagebox.showinfo('Activity Detector','Activity Detector is already open. Use its existing window.',parent=root); root.destroy();return
    try:
        app=App(root,BASE/'data')
        legacy=BASE.parent/'alerts.csv' if getattr(sys,'frozen',False) else BASE/'alerts.csv'
        try:app.store.import_legacy(legacy); app.refresh_tables()
        except Exception as exc:app.notice.set('Old history was not imported: '+str(exc))
        root.deiconify()
        if args.start:app.toggle()
        root.mainloop()
    except Exception as exc:
        messagebox.showerror('Activity Detector could not start',str(exc),parent=root)
    finally:
        ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(mutex))

if __name__=='__main__':main()
