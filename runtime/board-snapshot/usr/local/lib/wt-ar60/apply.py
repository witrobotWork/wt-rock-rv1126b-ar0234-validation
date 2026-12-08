import subprocess,time,json
time.sleep(2)
for node in ['/dev/v4l-subdev4','/dev/v4l-subdev9']:
 for name,value in [('exposure',1464),('analogue_gain',16)]:
  subprocess.run(['/usr/local/bin/wt-camera-control','--set',node,name,str(value)],check=True)
