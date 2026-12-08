/* SPDX-License-Identifier: MIT
 * Standard V4L2 control bridge for AR0234 / SC233HGS. No direct I2C/GPIO.
 * Refuses other subdevices and out-of-range, inactive or read-only settings.
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <linux/v4l2-subdev.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

static int call(int fd,unsigned long op,void *data){int r;do{r=ioctl(fd,op,data);}while(r<0&&errno==EINTR);return r;}
static int valid_node(const char *path){const char *p="/dev/v4l-subdev";size_t n=strlen(p);if(strncmp(path,p,n)||!path[n])return 0;while(path[n])if(!isdigit((unsigned char)path[n++]))return 0;return 1;}
static int sensor_name(const char *path,char *name,size_t size){char file[192];snprintf(file,sizeof(file),"/sys/class/video4linux/%s/name",strrchr(path,'/')+1);FILE *f=fopen(file,"r");if(!f)return -1;if(!fgets(name,(int)size,f)){fclose(f);return -1;}fclose(f);name[strcspn(name,"\r\n")]=0;if(!strstr(name,"ar0234")&&!strstr(name,"sc233hgs"))return -1;for(size_t n=0;name[n];n++)if(!isalnum((unsigned char)name[n])&&name[n]!=' '&&name[n]!='_'&&name[n]!='-'&&name[n]!='.')name[n]='_';return 0;}
static int read_control(int fd,uint32_t id,struct v4l2_query_ext_ctrl *q,int64_t *value){memset(q,0,sizeof(*q));q->id=id;if(call(fd,VIDIOC_QUERY_EXT_CTRL,q)<0)return -1;struct v4l2_ext_control c;struct v4l2_ext_controls cs;memset(&c,0,sizeof(c));memset(&cs,0,sizeof(cs));c.id=id;cs.count=1;cs.controls=&c;if(call(fd,VIDIOC_G_EXT_CTRLS,&cs)<0)return -1;*value=q->type==V4L2_CTRL_TYPE_INTEGER64?c.value64:c.value;return 0;}
static uint32_t control_id(const char *name){if(!strcmp(name,"exposure"))return V4L2_CID_EXPOSURE;if(!strcmp(name,"analogue_gain"))return V4L2_CID_ANALOGUE_GAIN;if(!strcmp(name,"gain"))return V4L2_CID_GAIN;return 0;}
static int list_sensors(void){int first=1;printf("{\"ok\":true,\"sensors\":[");for(int n=0;n<64;n++){char path[80],name[128];snprintf(path,sizeof(path),"/dev/v4l-subdev%d",n);if(sensor_name(path,name,sizeof(name))<0)continue;printf("%s{\"node\":\"%s\",\"name\":\"%s\"}",first?"":",",path,name);first=0;}puts("]}");return 0;}
int main(int argc,char **argv){
 if(argc==2&&!strcmp(argv[1],"--list"))return list_sensors();
 if(argc<3||!valid_node(argv[2])){fprintf(stderr,"Use --list, --get /dev/v4l-subdevN, or --set NODE exposure|analogue_gain|gain VALUE\n");return 2;}
 char name[128];if(sensor_name(argv[2],name,sizeof(name))<0){fprintf(stderr,"Target is not an identified AR0234/SC233HGS subdevice\n");return 2;}
 int set=argc==5&&!strcmp(argv[1],"--set");if(!set&&(argc!=3||strcmp(argv[1],"--get")))return 2;
 int fd=open(argv[2],(set?O_RDWR:O_RDONLY)|O_CLOEXEC);if(fd<0){perror("open subdev");return 1;}
 if(set){
  uint32_t id=control_id(argv[3]);char *end;errno=0;long long parsed=strtoll(argv[4],&end,10);struct v4l2_query_ext_ctrl q;int64_t old;
  if(!id||errno||*end||read_control(fd,id,&q,&old)<0){fprintf(stderr,"Unsupported control or invalid value\n");close(fd);return 2;}
  if(q.flags&(V4L2_CTRL_FLAG_READ_ONLY|V4L2_CTRL_FLAG_DISABLED|V4L2_CTRL_FLAG_INACTIVE)||parsed<q.minimum||parsed>q.maximum||(q.step&&(uint64_t)(parsed-q.minimum)%q.step)){fprintf(stderr,"Control is not writable or value outside reported range/step\n");close(fd);return 2;}
  struct v4l2_ext_control c;struct v4l2_ext_controls cs;memset(&c,0,sizeof(c));memset(&cs,0,sizeof(cs));c.id=id;if(q.type==V4L2_CTRL_TYPE_INTEGER64)c.value64=parsed;else c.value=(int32_t)parsed;cs.count=1;cs.controls=&c;
  if(call(fd,VIDIOC_S_EXT_CTRLS,&cs)<0){perror("set control");close(fd);return 1;}int64_t after;if(read_control(fd,id,&q,&after)<0||after!=parsed){fprintf(stderr,"Control readback mismatch\n");close(fd);return 1;}
  printf("{\"ok\":true,\"node\":\"%s\",\"name\":\"%s\",\"control\":\"%s\",\"value\":%lld,\"readback_verified\":true,\"sensor_register_measurement\":false}\n",argv[2],name,argv[3],(long long)after);close(fd);return 0;
 }
 struct v4l2_subdev_format format;memset(&format,0,sizeof(format));format.pad=0;format.which=V4L2_SUBDEV_FORMAT_ACTIVE;int have_format=call(fd,VIDIOC_SUBDEV_G_FMT,&format)==0;
 struct {const char *name;uint32_t id;} controls[]={{"exposure",V4L2_CID_EXPOSURE},{"analogue_gain",V4L2_CID_ANALOGUE_GAIN},{"gain",V4L2_CID_GAIN},{"hblank",V4L2_CID_HBLANK},{"vblank",V4L2_CID_VBLANK},{"pixel_rate",V4L2_CID_PIXEL_RATE}};
 printf("{\"ok\":true,\"node\":\"%s\",\"name\":\"%s\",\"width\":%u,\"height\":%u,\"controls\":{",argv[2],name,have_format?format.format.width:0,have_format?format.format.height:0);
 for(size_t n=0;n<sizeof(controls)/sizeof(controls[0]);n++){struct v4l2_query_ext_ctrl q;int64_t value;int found=read_control(fd,controls[n].id,&q,&value)==0;printf("%s\"%s\":{\"available\":%s",n?",":"",controls[n].name,found?"true":"false");if(found)printf(",\"value\":%lld,\"min\":%lld,\"max\":%lld,\"step\":%llu,\"flags\":%u,\"writable\":%s",(long long)value,(long long)q.minimum,(long long)q.maximum,(unsigned long long)q.step,q.flags,!(q.flags&(V4L2_CTRL_FLAG_READ_ONLY|V4L2_CTRL_FLAG_DISABLED|V4L2_CTRL_FLAG_INACTIVE))?"true":"false");printf("}");}
 puts("},\"exposure_native_unit\":\"sensor rows, not milliseconds\",\"actual_capture_fps_measured\":false}");close(fd);return 0;
}
