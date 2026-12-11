/* SPDX-License-Identifier: MIT
 * Bounded CIF RAW10 -> phase-preserved Bayer8 preview. Framed stdout; stderr logs.
 * Exact Linux6.1.141 rkcif-config.h memory-mode UAPI: private+0 GET, +1 SET.
 * No sensor register, GPIO, FPS, gain, module or service changes.
 */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/videodev2.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
extern unsigned long compat_strtoul(const char*,char**,int) __asm__("strtoul");
#define strtoul compat_strtoul
#define GET_MEMORY _IOR('V', BASE_VIDIOC_PRIVATE + 0, int)
#define SET_MEMORY _IOW('V', BASE_VIDIOC_PRIVATE + 1, int)
static volatile sig_atomic_t stop;
static void halt(int s){(void)s;stop=1;}
static int call(int fd,unsigned long op,void *p){int r;do{r=ioctl(fd,op,p);}while(r<0&&errno==EINTR&&!stop);return r;}
static double now(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec+t.tv_nsec/1e9;}
static void u32(unsigned char *p,uint32_t x){for(int n=0;n<4;n++)p[n]=(unsigned char)(x>>(n*8));}
static void u64(unsigned char *p,uint64_t x){for(int n=0;n<8;n++)p[n]=(unsigned char)(x>>(n*8));}
static int output(const void *data,size_t n){const unsigned char *p=data;double until=now()+2;while(n&&!stop){struct pollfd f={STDOUT_FILENO,POLLOUT,0};int r=poll(&f,1,100);if(r<0&&errno!=EINTR)return -1;if(now()>until)return -1;if(r<=0)continue;ssize_t k=write(STDOUT_FILENO,p,n);if(k<0){if(errno==EINTR||errno==EAGAIN)continue;return -1;}if(!k)return -1;p+=k;n-=(size_t)k;}return n?-1:0;}
static int fsync_safe(void){FILE *f=fopen("/sys/kernel/debug/gpio","r");if(!f)return 0;char b[512];int a=0,c=0;while(fgets(b,sizeof(b),f)){if(!strstr(b,"sc-fsync-input")||!strstr(b," in "))continue;if(strstr(b,"gpio-136 "))a=1;if(strstr(b,"gpio-137 "))c=1;}fclose(f);return a&&c;}
#include "pipeline.h"
struct map {void *p;size_t n;};
int main(int argc,char **argv){
 if(argc==3&&!strcmp(argv[1],"--bench")){if(load_lut(argv[2]))return 2;return bench();}
 if((argc!=5)||(strcmp(argv[1],"/dev/video11") && strcmp(argv[1],"/dev/video0"))){fprintf(stderr,"Use confirmed CSI1 /dev/video11 SECONDS SCALE(1|2|3|4|6) [--brightness-trace]\n");return 2;}
 int measure=0;if(load_lut(argv[4]))return 2;if(enc_init())return 2;
 char *end;unsigned long seconds=strtoul(argv[2],&end,10);if(*end||seconds<1||seconds>1800)return 2;unsigned long scale=strtoul(argv[3],&end,10);if(*end||(scale!=1&&scale!=2&&scale!=3&&scale!=4&&scale!=6))return 2;
 if(!fsync_safe()){fprintf(stderr,"FSYNC input guard failed\n");return 2;}
 int fd=-1,active=0,requested=0,changed=0,old_mode=-1,result=1;struct map maps[4]={{0}};unsigned char *packet=NULL,*coded=NULL;struct v4l2_format old;memset(&old,0,sizeof(old));
 /* Stable zlib C ABI, existing board library only; no install or header ABI struct. */
 void *codec=dlopen("/usr/lib/aarch64-linux-gnu/libz.so.1",RTLD_NOW|RTLD_LOCAL);
 unsigned long (*bound)(unsigned long)=codec?dlsym(codec,"compressBound"):NULL;
 int (*compress_frame)(unsigned char*,unsigned long*,const unsigned char*,unsigned long,int)=codec?dlsym(codec,"compress2"):NULL;
 if(!codec||!bound||!compress_frame){fprintf(stderr,"Existing zlib unavailable; no capture changes\n");if(codec)dlclose(codec);return 2;}
 enum v4l2_buf_type type=V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
 signal(SIGINT,halt);signal(SIGTERM,halt);signal(SIGALRM,halt);signal(SIGPIPE,halt);alarm((unsigned)seconds+5);
 fd=open(argv[1],O_RDWR|O_NONBLOCK|O_CLOEXEC);if(fd<0){perror("open");goto done;}
 struct v4l2_capability cap;memset(&cap,0,sizeof(cap));if(call(fd,VIDIOC_QUERYCAP,&cap)<0||strncmp((char*)cap.driver,"rkcif",5)){fprintf(stderr,"Not confirmed CIF\n");goto done;}
 if(!(cap.device_caps&V4L2_CAP_VIDEO_CAPTURE_MPLANE)){fprintf(stderr,"Not MPLANE CIF\n");goto done;}
 old.type=type;if(call(fd,VIDIOC_G_FMT,&old)<0){perror("G_FMT");goto done;}
 if(old.fmt.pix_mp.width!=1920||old.fmt.pix_mp.height!=1200||old.fmt.pix_mp.pixelformat!=V4L2_PIX_FMT_SBGGR10){fprintf(stderr,"Wrong original RAW mode\n");goto done;}
 struct v4l2_format idle=old;if(call(fd,VIDIOC_S_FMT,&idle)<0){perror("Idle S_FMT guard (no mode change)");goto done;}
 if(call(fd,GET_MEMORY,&old_mode)<0||old_mode<0||old_mode>2){perror("GET memory");goto done;}
 int low=1;if(call(fd,SET_MEMORY,&low)<0){perror("SET memory");goto done;}changed=1;
 struct v4l2_format fmt=old;if(call(fd,VIDIOC_S_FMT,&fmt)<0){perror("S_FMT word-low");goto done;}
 if(fmt.fmt.pix_mp.width!=1920||fmt.fmt.pix_mp.height!=1200||fmt.fmt.pix_mp.pixelformat!=V4L2_PIX_FMT_SBGGR10||fmt.fmt.pix_mp.num_planes!=1||fmt.fmt.pix_mp.plane_fmt[0].bytesperline!=3840||fmt.fmt.pix_mp.plane_fmt[0].sizeimage!=4608000){fprintf(stderr,"Unexpected unpacked layout\n");goto done;}
 unsigned width=1920/(unsigned)scale,height=1080/(unsigned)scale;size_t payload=(size_t)width*height;
 packet=malloc(payload+32);coded=malloc(bound(payload)+32);if(!packet||!coded)goto done;memcpy(packet,"WTB1",4);u32(packet+4,width);u32(packet+8,height);u32(packet+12,(uint32_t)payload);
 struct v4l2_requestbuffers req;memset(&req,0,sizeof(req));req.type=type;req.memory=V4L2_MEMORY_MMAP;req.count=4;
 if(call(fd,VIDIOC_REQBUFS,&req)<0){perror("REQBUFS");goto done;}requested=1;if(!req.count||req.count>4)goto done;
 for(unsigned i=0;i<req.count;i++){struct v4l2_buffer b;struct v4l2_plane plane;memset(&b,0,sizeof(b));memset(&plane,0,sizeof(plane));b.type=type;b.memory=V4L2_MEMORY_MMAP;b.index=i;b.m.planes=&plane;b.length=1;if(call(fd,VIDIOC_QUERYBUF,&b)<0)goto done;if(plane.length<4608000||plane.length>16*1024*1024)goto done;maps[i].n=plane.length;maps[i].p=mmap(NULL,plane.length,PROT_READ|PROT_WRITE,MAP_SHARED,fd,plane.m.mem_offset);if(maps[i].p==MAP_FAILED){maps[i].p=NULL;goto done;}if(call(fd,VIDIOC_QBUF,&b)<0)goto done;}
 if(call(fd,VIDIOC_STREAMON,&type)<0){perror("STREAMON");goto done;}active=1;if(pipeline_start())goto done;int next_slot=0;
 fprintf(stderr,"REAL_RAW_PREVIEW source=1920x1200 word-low10 bayer=%ux%u declared_pattern=BGGR bound=%lus original_memory_mode=%d\n",width,height,seconds,old_mode);fflush(stderr);
 double deadline=now()+seconds,first_ts=0,last_ts=0,conversion_time=0,compression_time=0,send_time=0;unsigned frames=0,gaps=0,errors=0,previous=0,stale_skipped=0;unsigned long long wire_bytes=0;int flags=fcntl(STDOUT_FILENO,F_GETFL,0);if(flags<0||fcntl(STDOUT_FILENO,F_SETFL,flags|O_NONBLOCK)<0)goto done;
 while(!stop&&now()<deadline){struct pollfd f={fd,POLLIN|POLLPRI,0};int ready=poll(&f,1,200);if(ready<0){if(errno==EINTR)continue;goto done;}if(!ready)continue;
  struct v4l2_buffer b;struct v4l2_plane plane;memset(&b,0,sizeof(b));memset(&plane,0,sizeof(plane));b.type=type;b.memory=V4L2_MEMORY_MMAP;b.m.planes=&plane;b.length=1;
  if(call(fd,VIDIOC_DQBUF,&b)<0){if(errno==EAGAIN)continue;goto done;}
  /* Discard already queued older preview frames instead of building delay. */
  for(unsigned drain=0;drain+1<req.count;drain++){
   struct v4l2_buffer newer;struct v4l2_plane np;memset(&newer,0,sizeof(newer));memset(&np,0,sizeof(np));newer.type=type;newer.memory=V4L2_MEMORY_MMAP;newer.m.planes=&np;newer.length=1;
   if(call(fd,VIDIOC_DQBUF,&newer)<0){if(errno==EAGAIN)break;goto done;}
   if(newer.index>=req.count||call(fd,VIDIOC_QBUF,&b)<0)goto done;
   b=newer;plane=np;b.m.planes=&plane;stale_skipped++;
  }
  if(b.index>=req.count||plane.data_offset>plane.bytesused||plane.bytesused>maps[b.index].n||plane.bytesused-plane.data_offset<4608000){fprintf(stderr,"Invalid RAW buffer\n");goto done;}
  double convert_begin=now();
  const unsigned char *src=(const unsigned char*)maps[b.index].p+plane.data_offset;unsigned bad=0;
  /* Keep each 2x2 CFA block's phase. Do NOT average R/G/B into grayscale. */
  int slot=acquire_slot(next_slot);if(slot<0)goto done;
  mpp_buffer_sync_begin(slots[slot].buf);
  demosaic((const uint16_t*)(src+60*3840),mpp_buffer_get_ptr(slots[slot].buf));
  mpp_buffer_sync_end(slots[slot].buf);
  uint64_t ts=(uint64_t)b.timestamp.tv_sec*1000000+b.timestamp.tv_usec;u32(packet+16,b.sequence);u32(packet+20,b.flags);u64(packet+24,ts);
  if(frames&&b.sequence!=previous+1){gaps++;}
  previous=b.sequence;
  if(b.flags&V4L2_BUF_FLAG_ERROR){errors++;}
  if(!frames){first_ts=ts/1e6;}
  last_ts=ts/1e6;
  uint32_t captured_seq=b.sequence,captured_flags=b.flags;
  if(call(fd,VIDIOC_QBUF,&b)<0)goto done;
  if(bad){fprintf(stderr,"Nonzero high bits in expected low-aligned RAW10; no guessed decoding\n");goto done;}
  conversion_time+=now()-convert_begin;
  if(measure){
   unsigned long sum=0,count=0;for(unsigned y=height/4;y<height*3/4;y++)for(unsigned x=width/4;x<width*3/4;x++){sum+=packet[32+(size_t)y*width+x];count++;}
   if(frames>=15)fprintf(stderr,"BRIGHTNESS seq=%u timestamp_us=%llu mean=%.9f\n",b.sequence,(unsigned long long)ts,count?(double)sum/count:0.0);
   frames++;continue;
  }
  submit_slot(slot,ts,captured_seq,captured_flags);next_slot=(next_slot+1)%3;frames++;
 }
 fprintf(stderr,"PREVIEW_SOURCE_RESULT sent=%u sensor_sequence_gaps=%u buffer_errors=%u timestamp_span=%.6f forwarded_sensor_timestamp_fps=%.6f stale_preview_frames_skipped=%u wire_bytes=%llu conversion_ms=%.3f compression_ms=%.3f send_ms=%.3f\n",frames,gaps,errors,last_ts-first_ts,frames>1&&last_ts>first_ts?(frames-1)/(last_ts-first_ts):0.0,stale_skipped,wire_bytes,frames?conversion_time*1000/frames:0,frames?compression_time*1000/frames:0,frames?send_time*1000/frames:0);result=(!frames||errors)?2:0;
 done:
 alarm(0);pipeline_finish();if(encoder_failed)result=1;if(active&&call(fd,VIDIOC_STREAMOFF,&type)<0){perror("STREAMOFF");result=1;}
 for(int i=0;i<4;i++)if(maps[i].p)munmap(maps[i].p,maps[i].n);
 if(fd>=0&&requested){struct v4l2_requestbuffers r;memset(&r,0,sizeof(r));r.type=type;r.memory=V4L2_MEMORY_MMAP;if(call(fd,VIDIOC_REQBUFS,&r)<0){perror("release");result=1;}}
 if(fd>=0&&changed){int restored=-1;if(call(fd,SET_MEMORY,&old_mode)<0||call(fd,VIDIOC_S_FMT,&old)<0||call(fd,GET_MEMORY,&restored)<0||restored!=old_mode){fprintf(stderr,"RESTORE_MEMORY_FORMAT_FAILED\n");result=1;}else fprintf(stderr,"ORIGINAL_MEMORY_AND_FORMAT_RESTORED mode=%d\n",restored);}
 if(fd>=0){close(fd);}
 enc_close();free(packet);free(coded);dlclose(codec);fprintf(stderr,"PREVIEW_TOOL_EXIT=%d\n",result);return result;
}
