#!/usr/bin/env python3
"""Windows AR0234/SC233HGS V4L2 control panel, standard library only.
No direct I2C/GPIO, force loading, flashing, camera restart or automatic FPS
change. Camera serial must be entered/explicitly supplied. Preview needs an
already validated local stream; no placeholder is presented as a camera frame.
"""
import argparse
import json
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox, ttk


class Panel:
    def __init__(self,root,adb,serial=''):
        self.root=root;root.title('WT-Rock 相机参数 · AR0234 / SC233HGS');root.geometry('850x620')
        self.results=queue.Queue();self.cameras={};self.info=None;self.busy=False;self.preview=None
        self.adb=tk.StringVar(value=adb);self.serial=tk.StringVar(value=serial);self.sensor=tk.StringVar();self.url=tk.StringVar()
        self.status=tk.StringVar(value='未连接。先明确选择板卡，再读取实际传感器和控制范围。')
        frame=ttk.Frame(root,padding=14);frame.pack(fill='both',expand=True)
        for row,(label,var) in enumerate([('ADB工具',self.adb),('目标序列号（本机使用，不保存）',self.serial)]):
            ttk.Label(frame,text=label).grid(row=row,column=0,sticky='w');ttk.Entry(frame,textvariable=var,width=65).grid(row=row,column=1,columnspan=3,sticky='ew',pady=4)
        ttk.Button(frame,text='枚举ADB设备',command=self.enumerate).grid(row=2,column=0,sticky='w',pady=8)
        ttk.Button(frame,text='读取该板相机',command=self.discover).grid(row=2,column=1,sticky='w')
        self.combo=ttk.Combobox(frame,textvariable=self.sensor,state='readonly',width=56);self.combo.grid(row=3,column=0,columnspan=3,sticky='ew',pady=8)
        self.combo.bind('<<ComboboxSelected>>',lambda event:self.clear_parameters())
        ttk.Button(frame,text='读取参数',command=self.refresh).grid(row=3,column=3)
        self.rows={}
        for row,(name,label) in enumerate([('exposure','曝光（驱动行单位）'),('analogue_gain','模拟增益（驱动原生单位）'),('gain','通用增益（若驱动提供）')],4):
            ttk.Label(frame,text=label).grid(row=row,column=0,sticky='w',pady=8)
            var=tk.StringVar();spin=ttk.Spinbox(frame,textvariable=var,width=16,state='disabled');spin.grid(row=row,column=1,sticky='w')
            desc=ttk.Label(frame,text='尚未读取');desc.grid(row=row,column=2,sticky='w')
            button=ttk.Button(frame,text='应用并回读',state='disabled',command=lambda key=name:self.apply(key));button.grid(row=row,column=3)
            self.rows[name]=(var,spin,desc,button)
        self.timing=tk.StringVar(value='帧率尚未实测；读取到的帧周期只能作元数据估算。')
        ttk.Label(frame,textvariable=self.timing,wraplength=790).grid(row=7,column=0,columnspan=4,sticky='w',pady=12)
        presets=ttk.Frame(frame);presets.grid(row=8,column=0,columnspan=4,sticky='w')
        ttk.Button(presets,text='50Hz光源：尝试10ms曝光',command=lambda:self.preset(10.0)).pack(side='left',padx=4)
        ttk.Button(presets,text='60Hz光源：尝试8.33ms曝光',command=lambda:self.preset(1000/120)).pack(side='left',padx=4)
        ttk.Label(frame,text='预设仅在实际曝光范围允许时设置；不保证消除任意PWM灯闪，不会自动降到30fps。',wraplength=790).grid(row=9,column=0,columnspan=4,sticky='w',pady=9)
        ttk.Separator(frame).grid(row=10,column=0,columnspan=4,sticky='ew',pady=8)
        ttk.Label(frame,text='已验证的本地预览流URL').grid(row=11,column=0,sticky='w')
        ttk.Entry(frame,textvariable=self.url,width=56).grid(row=11,column=1,columnspan=2,sticky='ew')
        ttk.Button(frame,text='弹出真实流预览',command=self.play).grid(row=11,column=3)
        ttk.Label(frame,text='预览流为空或未出帧时不显示假画面。当前RAW/ISP/编码/电脑显示FPS需要分别验收。',wraplength=790).grid(row=12,column=0,columnspan=4,sticky='w',pady=9)
        ttk.Label(frame,textvariable=self.status,wraplength=790).grid(row=13,column=0,columnspan=4,sticky='w',pady=12)
        frame.columnconfigure(2,weight=1);root.after(100,self.pump);root.protocol('WM_DELETE_WINDOW',self.close)
    def base(self,selected=True):
        executable=self.adb.get().strip()
        if not executable or not Path(executable).is_file():raise ValueError('请选择可信的adb.exe工具路径。')
        args=[executable,'-H','127.0.0.1','-P','5037']
        if selected:
            serial=self.serial.get().strip()
            if not re.fullmatch(r'[A-Za-z0-9._:-]+',serial):raise ValueError('必须明确输入目标板序列号，不自动猜选设备。')
            args+=['-s',serial]
        return args
    def invoke(self,argv):
        env=os.environ.copy()
        for key in ('ADB_SERVER_SOCKET','ANDROID_ADB_SERVER_ADDRESS','ANDROID_ADB_SERVER_PORT','ANDROID_SERIAL','ADB_TRACE'):env.pop(key,None)
        result=subprocess.run(argv,capture_output=True,timeout=12,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        out=result.stdout.decode('utf-8',errors='replace')
        if result.returncode:raise RuntimeError(result.stderr.decode('utf-8',errors='replace')[-300:])
        return out
    def remote(self,args,base):
        command='/usr/local/bin/wt-camera-control '+' '.join(args)
        wrapped='( '+command+' ); rc=$?; printf "\\n__CAM_RC__=%s\\n" "$rc"; exit "$rc"'
        output=self.invoke(base+['shell',wrapped]);rc=re.findall(r'__CAM_RC__=(\d+)',output)
        if rc!=['0']:raise RuntimeError('板端控制命令失败或未返回完整标记，不自动重试。')
        values=[]
        for line in output.splitlines():
            if line.strip().startswith('{'):
                try:values.append(json.loads(line))
                except json.JSONDecodeError:pass
        if len(values)!=1 or not values[0].get('ok'):raise RuntimeError('板端没有返回唯一有效JSON结果。')
        return values[0]
    def work(self,call,callback):
        if self.busy:return
        self.busy=True;self.status.set('正在读取/操作；超时即停止，不重启相机或ADB。')
        def worker():
            try:self.results.put((callback,call(),None))
            except Exception as error:self.results.put((callback,None,str(error)))
        threading.Thread(target=worker,daemon=True).start()
    def pump(self):
        try:
            while True:
                callback,value,error=self.results.get_nowait();self.busy=False
                if error:self.status.set('失败：'+error)
                else:
                    try:callback(value)
                    except Exception as callback_error:self.status.set('失败：'+str(callback_error))
        except queue.Empty:pass
        self.root.after(100,self.pump)
    def enumerate(self):
        try:args=self.base(False)+['devices','-l']
        except Exception as error:self.status.set(str(error));return
        self.work(lambda:self.invoke(args),lambda text:messagebox.showinfo('仅本机显示的ADB列表',text+'\n请明确输入目标序列号；不会自动选择。'))
    def clear_parameters(self):
        self.info=None
        for var,spin,label,button in self.rows.values():
            var.set('');spin.configure(state='disabled');button.configure(state='disabled');label.configure(text='请读取当前相机参数')
        self.timing.set('当前相机参数未读取；帧率尚未实测。')
    def current_target(self,base):
        if base!=self.base():
            self.clear_parameters();raise ValueError('目标板卡已改变，已丢弃旧结果；请重新读取。')
    def discover(self):
        try:base=self.base()
        except Exception as error:self.status.set(str(error));return
        self.work(lambda:self.remote(['--list'],base),lambda result:self.show_sensors(result,base))
    def show_sensors(self,result,base):
        self.current_target(base)
        self.cameras={}
        for item in result['sensors']:
            node=item['node'];name=item['name']
            if not re.fullmatch(r'/dev/v4l-subdev\d+',node):continue
            interface='CSI0' if re.search(r'\b4-00',name) else 'CSI1' if re.search(r'\b1-00',name) else '待核接口'
            self.cameras[interface+' · '+name+' · '+node]=node
        self.combo['values']=list(self.cameras)
        self.clear_parameters()
        self.sensor.set('')
        if self.cameras:self.combo.current(0)
        self.status.set('找到%d个实际注册的AR/SC子设备；选择后读取参数。'%len(self.cameras))
    def node(self):
        node=self.cameras.get(self.sensor.get())
        if not node:raise ValueError('请先读取并明确选择已注册相机。')
        return node
    def refresh(self):
        try:node=self.node();base=self.base()
        except Exception as error:self.status.set(str(error));return
        self.work(lambda:self.remote(['--get',node],base),lambda result:self.display(result,base))
    def display(self,result,base):
        self.current_target(base)
        if result['node']!=self.node():
            self.clear_parameters();self.status.set('相机选择已改变，已丢弃旧读数；请读取当前相机参数。');return
        self.info=result;self.info_base=base
        for key,(var,spin,label,button) in self.rows.items():
            item=result['controls'].get(key,{})
            if not item.get('available'):
                var.set('');spin.configure(state='disabled');button.configure(state='disabled');label.configure(text='驱动未提供，不虚构此能力');continue
            var.set(str(item['value']));spin.configure(from_=item['min'],to=item['max'],increment=max(1,item['step']),state='normal' if item['writable'] else 'disabled')
            button.configure(state='normal' if item['writable'] else 'disabled');label.configure(text='%s … %s，步长%s%s'%(item['min'],item['max'],item['step'],'' if item['writable'] else '（只读）'))
        try:
            controls=result['controls'];h=controls['hblank']['value'];v=controls['vblank']['value'];rate=controls['pixel_rate']['value'];line_ns=(result['width']+h)*1e9/rate
            nominal=1e9/((result['height']+v)*line_ns);exposure=controls['exposure']['value']*line_ns/1e6
            self.timing.set('曝光约%.3fms；元数据推算名义帧率%.3ffps（不是实测）。当前安全范围内调节；≥60fps需采集时间戳验证。'%(exposure,nominal))
        except (KeyError,ZeroDivisionError):self.timing.set('驱动未提供足够行时序元数据；显示原生曝光单位，不猜毫秒或实测FPS。')
        self.status.set('已读取'+result['name']+'；设置只通过标准V4L2并回读确认。')
    def apply(self,key):
        try:
            node=self.node();base=self.base()
            if not self.info or self.info['node']!=node or self.info_base!=base:raise ValueError('请先读取当前板卡、当前相机的实际参数。')
            value=int(self.rows[key][0].get());item=self.info['controls'][key]
            if not item.get('writable') or not item['min']<=value<=item['max'] or (value-item['min'])%max(1,item['step']):raise ValueError('值不在驱动报告范围/步长内。')
        except Exception as error:self.status.set(str(error));return
        self.work(lambda:self.remote(['--set',node,key,str(value)],base),lambda result:self.show_applied(result,base))
    def show_applied(self,result,base):
        self.current_target(base)
        if result['node']!=self.node():
            self.clear_parameters();self.status.set('原选择相机已完成设置；当前相机已改变，请重新读取。');return
        if self.info:self.info['controls'][result['control']]['value']=result['value']
        self.status.set('已设置并回读%s=%s（驱动控制回读，不是寄存器测量）；是否消闪仍需真实画面验证。'%(result['control'],result['value']))
    def preset(self,milliseconds):
        try:
            if not self.info or self.info['node']!=self.node() or self.info_base!=self.base():raise ValueError('请先读取当前板卡、当前相机的参数。')
            c=self.info['controls'];line_ns=(self.info['width']+c['hblank']['value'])*1e9/c['pixel_rate']['value'];item=c['exposure'];rows=round(milliseconds*1e6/line_ns);step=max(1,item['step']);rows=item['min']+round((rows-item['min'])/step)*step
            if not item.get('writable') or not item['min']<=rows<=item['max']:raise ValueError('当前曝光上限约%.3fms，容不下%.3fms；先验证合适帧长/帧率，面板不会自动降FPS。'%(item['max']*line_ns/1e6,milliseconds))
            self.rows['exposure'][0].set(str(rows));self.apply('exposure')
        except Exception as error:self.status.set(str(error))
    def play(self):
        url=self.url.get().strip();player=shutil.which('ffplay')
        if not re.fullmatch(r'rtsp://127\.0\.0\.1:\d{1,5}/[A-Za-z0-9_./-]+',url):self.status.set('只接受已验证、由本机ADB转发的127.0.0.1 RTSP流；无真实流不能显示画面。');return
        if not player:self.status.set('未找到现有ffplay；不自动下载播放器。');return
        if self.preview and self.preview.poll() is None:self.status.set('预览窗口已运行。');return
        self.preview=subprocess.Popen([player,'-window_title','WT-Rock 实际相机流预览','-rtsp_transport','tcp','-fflags','nobuffer','-flags','low_delay',url],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        self.status.set('已启动本地播放器；这是流连接尝试，不是出帧/帧率通过结论。')
    def close(self):
        if self.preview and self.preview.poll() is None:self.preview.terminate()
        self.root.destroy()


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--adb');ap.add_argument('--serial',default='');ap.add_argument('--self-test',action='store_true');a=ap.parse_args()
    fallback=Path(os.environ.get('LOCALAPPDATA',str(Path.home()/'AppData/Local')))/'Android/Sdk/platform-tools/adb.exe'
    root=tk.Tk();panel=Panel(root,a.adb or shutil.which('adb') or str(fallback),a.serial)
    if a.self_test:
        root.withdraw();assert len(panel.rows)==3 and panel.info is None
        assert all(str(value[3]['state'])=='disabled' for value in panel.rows.values())
        root.update_idletasks();root.destroy();print('UI_CONSTRUCTION_SMOKE_PASS no ADB, camera, preview or control operation performed');return
    root.mainloop()


if __name__=='__main__':main()
