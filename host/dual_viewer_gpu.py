import av,cv2,numpy as np,threading,time,json,collections,traceback,subprocess,runpy
from pathlib import Path
from fractions import Fraction
import ctypes
import sys,atexit,os,argparse
parser=argparse.ArgumentParser()
parser.add_argument('--serial', required=True, help='Explicit adb device serial; no automatic selection')
parser.add_argument('--adb', default='adb')
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--test-capture', action='store_true')
args=parser.parse_args()
# A second invocation must not open another pair of RTSP connections.
ctypes.windll.kernel32.CreateMutexW.restype=ctypes.c_void_p
instance_mutex=ctypes.windll.kernel32.CreateMutexW(None,False,'Local\\WT_ROCK_DUAL_AR0234_PREVIEW')
if ctypes.windll.kernel32.GetLastError()==183:
 print('An AR0234 preview is already running.');sys.exit(0)
atexit.register(lambda:ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(instance_mutex)))
import pygame
from pygame._sdl2.video import Window,Renderer,Texture
from concurrent.futures import ThreadPoolExecutor
file_worker=ThreadPoolExecutor(max_workers=1)
cv2.setNumThreads(1)
ctypes.windll.winmm.timeBeginPeriod(1)
OUT=args.output;OUT.mkdir(parents=True,exist_ok=False);stop=threading.Event();recording=threading.Event();lock=threading.Lock()
states=[dict(frame=None,latest_av=None,frame_seq=0,count=0,shown=0,rx=collections.deque(maxlen=600),pts=collections.deque(maxlen=600),errors=[],live=False,record_path=None,record_packets=0,first_rx=None,first_pts=None,relative_backlog_ms=0,conversion_skips=0) for _ in range(2)]
params={};events=[]
PROFILE=Path(__file__).with_name('ar-default-profile.json')
quality=json.loads(PROFILE.read_text(encoding='utf-8'));assert quality['sensor']=='AR0234' and quality['bindings']==['m00_b_ar0234 4-0010','m01_b_ar0234 1-0010']
luts=[None,None]
def save_photos(folder,stamp,snap,data,screen):
 for i,s in enumerate(data):
  if s['frame'] is not None:(folder/f'{stamp}-{snap}-stream{i}-1920x1080.png').write_bytes(cv2.imencode('.png',s['frame'])[1].tobytes())
 (folder/f'{stamp}-{snap}-dual-screen.png').write_bytes(cv2.imencode('.png',screen)[1].tobytes())
def rebuild_luts():
 for i,d in enumerate(quality['display']):
  table=np.empty((256,1,3),np.uint8)
  for c in range(3):
   black=d['black_bgr'][c];gain=d['wb_bgr'][c]
   for x in range(256):
    z=max(0,min(1,(x-black)/max(1,255-black)*gain));z=(((z**(1/d['gamma']))-.5)*d['contrast']+.5)*d['brightness'];table[x,0,c]=round(max(0,min(1,z))*255)
  luts[i]=table
rebuild_luts()
def receive(ch):
 st=states[ch];mux=None;vs=None
 try:
  c=av.open(f'rtsp://127.0.0.1:18574/live/{ch}',options={'rtsp_transport':'tcp','fflags':'nobuffer','flags':'low_delay','probesize':'32768','analyzeduration':'0'},timeout=(10,5))
  stream=c.streams.video[0];stream.codec_context.thread_count=2
  for packet in c.demux(stream):
   if stop.is_set():break
   frames=packet.decode()
   if recording.is_set():
    if mux is None and packet.is_keyframe:
     path=OUT/f'stream{ch}-{time.strftime("%H%M%S")}.mkv';mux=av.open(str(path),'w');vs=mux.add_stream_from_template(stream);st['record_path']=str(path)
    if mux is not None and packet.size:
     cp=av.Packet(bytes(packet));cp.pts=packet.pts;cp.dts=packet.dts;cp.time_base=packet.time_base;cp.stream=vs;mux.mux(cp);st['record_packets']+=1
   elif mux is not None:mux.close();mux=None;st['record_path']=None
   for f in frames:
    if f.width!=1920 or f.height not in (1080,1088):raise RuntimeError(f'Unexpected size {f.width}x{f.height}')
    now=time.perf_counter();pts=float(f.pts*f.time_base) if f.pts is not None else None
    with lock:
     if pts is not None and st['pts'] and pts<=st['pts'][-1]:st['errors'].append('Non-increasing PTS')
     st['latest_av']=f;st['count']+=1;st['live']=True;st['rx'].append(now)
     if st['first_rx'] is None:st['first_rx']=now;st['first_pts']=pts
     if pts is not None and st['first_pts'] is not None:st['relative_backlog_ms']=((now-st['first_rx'])-(pts-st['first_pts']))*1000
     if pts is not None:st['pts'].append(pts)
  if not stop.is_set():st['errors'].append('Unexpected end of RTSP stream')
 except Exception as e:st['errors'].append(str(e));st['trace']=traceback.format_exc()
 finally:
  st['live']=False
  if mux:mux.close()
  if 'c' in locals():c.close()

def convert_latest(ch):
 st=states[ch];previous=0
 while not stop.is_set():
  with lock:f=st['latest_av'];seq=st['count']
  if f is None or seq==previous:stop.wait(.001);continue
  image=f.to_ndarray(format='bgr24');image=image[(f.height-1080)//2:(f.height-1080)//2+1080]
  lut=luts[ch];identity=np.all(lut[:,0,:]==np.arange(256,dtype=np.uint8)[:,None])
  corrected=image if identity else cv2.LUT(image,lut);small=cv2.resize(corrected,(960,540))
  with lock:
   st['raw']=image;st['small']=small;st['frame']=corrected;st['frame_seq']=seq;st['conversion_skips']+=max(0,seq-previous-1)
  previous=seq
def controls():
 try:
  b=[args.adb,'-s',args.serial];e=os.environ.copy()
  while not stop.is_set():
   q=subprocess.run(b+['shell','/usr/local/bin/wt-camera-control --get /dev/v4l-subdev4; /usr/local/bin/wt-camera-control --get /dev/v4l-subdev9'],capture_output=True,timeout=12,env=e)
   vals=[]
   for x in q.stdout.decode(errors='replace').splitlines():
    if x.startswith('{'):vals.append(json.loads(x))
   with lock:
    for x in vals:params[x.get('name','unknown')]=x
   stop.wait(3)
 except Exception as e:events.append({'control_error':str(e)})
for ch in range(2):
 threading.Thread(target=receive,args=(ch,),daemon=True).start()
 threading.Thread(target=convert_latest,args=(ch,),daemon=True).start()
threading.Thread(target=controls,daemon=True).start()
name='WT-Rock Dual AR0234 | 1080p60 GPU preview'
pygame.init();window=Window(name,size=(1600,600),resizable=True);renderer=Renderer(window,accelerated=True,vsync=False);renderer.logical_size=(1920,680);texture=Texture(renderer,(1920,680),streaming=True)
start=time.perf_counter();last=[0,0];render_times=[collections.deque(maxlen=600),collections.deque(maxlen=600)];lastscreen=0;snap=0;laststatus=0;auto_done=set()
try:
 while not stop.is_set():
  now=time.perf_counter()
  with lock:data=[{**{k:v for k,v in s.items() if k!='latest_av'},"rx":list(s['rx'])[-180:],"pts":list(s['pts'])[-180:]} for s in states];param=dict(params)
  changed=any(s['frame_seq']!=last[i] for i,s in enumerate(data))
  if changed or now-lastscreen>.5:
   screen=np.zeros((680,1920,3),np.uint8)
   title='DUAL AR0234   1920x1080 | Target 60 fps | S: photos  R: native video  W: white-lock  B: covered-black  L: save  ESC: stop'
   cv2.putText(screen,title,(15,30),cv2.FONT_HERSHEY_SIMPLEX,.7,(230,230,230),1,cv2.LINE_AA)
   cv2.putText(screen,'Recording native H.264 packets (MKV)' if recording.is_set() else 'R records native ISP video; Windows color correction appears in S photos / screen recording',(15,60),cv2.FONT_HERSHEY_SIMPLEX,.65,(50,240,100),1)
   for i,s in enumerate(data):
    x=i*960
    if s['frame'] is not None:screen[90:630,x:x+960]=s['small']
    times=s['rx'];recent=[t for t in times[-180:] if t>=now-2];fps=(len(recent)-1)/(recent[-1]-recent[0]) if len(recent)>1 else 0
    if s['frame_seq']!=last[i]:render_times[i].append(now);last[i]=s['frame_seq'];states[i]['shown']+=1
    rt=[t for t in list(render_times[i])[-180:] if t>=now-2];rfps=(len(rt)-1)/(rt[-1]-rt[0]) if len(rt)>1 else 0
    text=f'Stream {i} | RX {fps:.1f} fps | Display {rfps:.1f} fps | frames {s["count"]} | errors {len(s["errors"])}'
    cv2.putText(screen,text,(x+10,85),cv2.FONT_HERSHEY_SIMPLEX,.60,(40,255,80),1,cv2.LINE_AA)
    # Controls are labelled by actual I2C identity until topology association is verified.
    names=sorted(param)
    if i<len(names):
     v=param[names[i]];c=v['controls'];exp=c['exposure']['value'];hblank=c['hblank']['value'];pix=c['pixel_rate']['value'];ms=exp*(v['width']+hblank)/pix*1000;gain=c['analogue_gain']['value']
     cv2.putText(screen,f'{names[i]} | exposure {exp} rows ~{ms:.3f}ms | gain {gain}',(x+8,655),cv2.FONT_HERSHEY_SIMPLEX,.57,(220,220,220),1)
    if s['errors']:cv2.putText(screen,s['errors'][-1][:90],(x+8,675),cv2.FONT_HERSHEY_SIMPLEX,.45,(0,0,255),1)
   texture.update(pygame.image.frombuffer(screen,(1920,680),'BGR'));renderer.clear();texture.draw();renderer.present();lastscreen=now
  key=255
  for event in pygame.event.get():
   if event.type==pygame.QUIT:key=27
   elif event.type==pygame.KEYDOWN:key=27 if event.key==pygame.K_ESCAPE else ord(event.unicode) if len(event.unicode)==1 else 255
  if not changed:time.sleep(.001)
  for sec,action in (((5,'r'),(12,'s'),(21,'r')) if '--test-capture' in sys.argv else ()):
   if now-start>=sec and sec not in auto_done:
    auto_done.add(sec);key=ord(action);break
  if key==27:break
  if key in (ord('r'),ord('R')):
   if recording.is_set():recording.clear()
   else:recording.set()
   events.append({'recording':recording.is_set(),'elapsed':now-start})
  if key in (ord('w'),ord('W'),ord('b'),ord('B')):
   try:
    updates=[]
    for i,st in enumerate(data):
     raw=st.get('raw')
     if raw is None:raise ValueError('No live color frame')
     h,w=raw.shape[:2];roi=raw[h*2//5:h*3//5:3,w*2//5:w*3//5:3] if key in (ord('w'),ord('W')) else raw[::8,::8]
     q=dict(quality['display'][i])
     if key in (ord('w'),ord('W')):
      if np.any(np.mean(roi>=245,axis=(0,1))>.01):raise ValueError('White sample clipped')
      means=np.mean(roi,axis=(0,1))-q['black_bgr'];target=float(np.mean(means))
      if np.min(means)<12:raise ValueError('White sample too dark')
      gains=(target/means).tolist()
      if any(not .25<=v<=4 for v in gains):raise ValueError('White sample not neutral')
      q['wb_bgr']=gains
     else:
      flat=roi.reshape(-1,3)
      if np.max(np.percentile(flat,99,axis=0))>64 or np.max(np.percentile(flat,99,axis=0)-np.percentile(flat,1,axis=0))>24:raise ValueError('Cover both lenses completely before B')
      q['black_bgr']=np.median(flat,axis=0).tolist();q['wb_bgr']=[1,1,1]
     updates.append(q)
    quality['display']=updates;rebuild_luts();events.append({'calibration':chr(key),'elapsed':now-start,'values':updates})
   except ValueError as e:events.append({'calibration_refused':str(e)})
  if key in (ord('l'),ord('L')):
   tmp=PROFILE.with_suffix('.tmp');tmp.write_text(json.dumps(quality,indent=2),encoding='utf-8');tmp.replace(PROFILE);events.append({'saved_profile':str(PROFILE),'elapsed':now-start})
  if key in (ord('s'),ord('S')):
   stamp=time.strftime('%Y%m%d-%H%M%S');snap+=1
   file_worker.submit(save_photos,OUT,stamp,snap,data,screen.copy());events.append({'snapshot':stamp,'counts':[s['count'] for s in data]})
  if now-start>20 and all(not s['live'] for s in data):break
  if now-laststatus>=5:
   laststatus=now
   metrics=[]
   for i,s in enumerate(states):
    ts=s['rx'];ps=s['pts'];rt=list(render_times[i])[-180:];metrics.append({'stream':i,'received_frames':s['count'],'wall_fps':(len(ts)-1)/(ts[-1]-ts[0]) if len(ts)>1 else 0,'media_fps':(len(ps)-1)/(ps[-1]-ps[0]) if len(ps)>1 else 0,'display_fps':(len(rt)-1)/(rt[-1]-rt[0]) if len(rt)>1 else 0,'relative_backlog_ms':s['relative_backlog_ms'],'conversion_skips':s['conversion_skips'],'errors':s['errors']})
   (OUT/'live-status.json').write_text(json.dumps({'elapsed':now-start,'metrics':metrics,'states':[{k:(v[-180:] if k in ['rx','pts'] else v) for k,v in s.items() if k not in ['frame','raw','small','trace','latest_av']} for s in data],'params':param,'events':events},ensure_ascii=False,indent=2),encoding='utf-8')
finally:
 recording.clear();stop.set();window.destroy();pygame.quit();ctypes.windll.winmm.timeEndPeriod(1);file_worker.shutdown(wait=True);time.sleep(.3)
 report={'elapsed':time.perf_counter()-start,'streams':[],'params':params,'events':events,'photos_and_recordings':str(OUT)}
 for i,s in enumerate(states):
  ts=s['rx'];pts=s['pts'];report['streams'].append({'received_frames':s['count'],'received_wall_fps':(len(ts)-1)/(ts[-1]-ts[0]) if len(ts)>1 else 0,'media_pts_fps':(len(pts)-1)/(pts[-1]-pts[0]) if len(pts)>1 else 0,'displayed_frames':s['shown'],'errors':s['errors'],'record_packets':s['record_packets']})
 (OUT/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
 print(json.dumps(report,ensure_ascii=False,indent=2),flush=True)
