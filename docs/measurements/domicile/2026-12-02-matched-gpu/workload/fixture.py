#!/usr/bin/env python3
import argparse,json,os,select,sys,time
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('directory',type=Path);p.add_argument('--hz',type=float,default=10);a=p.parse_args()
a.directory.mkdir(mode=0o700,parents=True,exist_ok=True)
fifo=a.directory/'control';os.mkfifo(fifo,0o600)
fd=os.open(fifo,os.O_RDWR|os.O_NONBLOCK)
mode='static';frames=0;changed=time.monotonic();next_frame=changed;buffer=b''
def state():
 t=a.directory/'state.tmp';t.write_text(json.dumps({'pid':os.getpid(),'mode':mode,'hz':a.hz,'frames_at_transition':frames,'changed_monotonic':changed}));t.replace(a.directory/'state.json')
def draw(c):
 sys.stdout.write('\x1b[H'+c);sys.stdout.flush()
sys.stdout.write('\x1b[?25l\x1b[2J\x1b[H.\nDomicile controlled terminal fixture');sys.stdout.flush();state()
try:
 while True:
  timeout=max(0,next_frame-time.monotonic()) if mode=='animate' else None
  ready,_,_=select.select([fd],[],[],timeout)
  if ready:
   buffer+=os.read(fd,4096)
   while b'\n' in buffer:
    line,buffer=buffer.split(b'\n',1)
    command=line.decode()
    if command=='quit':raise SystemExit
    if command not in ('static','animate'):raise ValueError('unknown fixture command')
    mode=command;changed=time.monotonic();next_frame=changed;state()
    if mode=='static':draw('.')
  if mode=='animate' and time.monotonic()>=next_frame:
   draw('|/-\\'[frames%4]);frames+=1;next_frame+=1/a.hz
   if next_frame<time.monotonic()-1/a.hz:next_frame=time.monotonic()+1/a.hz
finally:
 os.close(fd);sys.stdout.write('\x1b[?25h');sys.stdout.flush()
