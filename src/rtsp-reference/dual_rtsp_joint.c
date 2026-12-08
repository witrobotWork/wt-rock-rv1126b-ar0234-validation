/* Isolated WT-Rock benchmark: both ISP mainpaths -> H.264 -> local RTSP.
 * No LCD, VPSS/RGA, overlays, NPU, or video file writes.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include "rk_mpi_mb.h"
#include "rk_mpi_sys.h"
#include "rk_mpi_vi.h"
#include "rk_mpi_venc.h"
#include "rtsp_demo.h"

#define MAX_VPSS_GRP 2 /* Array bound used by shared RTSP owner; no VPSS used here. */
#define WT_RTSP_PORT 8554
#define VI_PIPE VI_MAX_PHY_PIPE_NUM
#define CAPTURE_COUNT 6

static const char *const devices[2] = {"/dev/video22", "/dev/video30"};
static rtsp_demo_handle g_rtsplive;
static rtsp_session_handle g_rtsp_session[2];
static atomic_bool g_quit = ATOMIC_VAR_INIT(false);
static bool bound[2];
static volatile sig_atomic_t signal_stop;
typedef struct { int chn, grp; } venc_ctx_t;

static RK_U64 TEST_COMM_GetNowUs(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0)
        return 0;
    return (RK_U64)ts.tv_sec * 1000000ULL + (RK_U64)ts.tv_nsec / 1000ULL;
}

#include "rtsp_owner_joint.inc"

struct capture_route {
    int channel, fps, width, height;
    atomic_uint got, skipped, submitted, capture_timeout, send_failed, release_failed;
};

static void stop_handler(int signal_number)
{
    (void)signal_number;
    signal_stop = 1;
}

static bool create_capture(int channel, int width, int height)
{
    VI_CHN_ATTR_S attr = {0};
    snprintf(attr.stIspOpt.aEntityName, sizeof(attr.stIspOpt.aEntityName), "%s", devices[channel]);
    attr.stIspOpt.u32BufCount = CAPTURE_COUNT;
    attr.stIspOpt.enCaptureType = VI_V4L2_CAPTURE_TYPE_VIDEO_CAPTURE;
    attr.stIspOpt.bNoUseLibV4L2 = RK_FALSE;
    attr.stIspOpt.enMemoryType = VI_V4L2_MEMORY_TYPE_DMABUF;
    attr.u32Depth = 0;
    attr.enPixelFormat = RK_FMT_YUV420SP;
    attr.enCompressMode = COMPRESS_MODE_NONE;
    attr.stSize.u32Width = width;
    attr.stSize.u32Height = height;
    attr.stFrameRate.s32SrcFrameRate = -1;
    attr.stFrameRate.s32DstFrameRate = -1;
    RK_S32 rc = RK_MPI_VI_SetChnAttr(VI_PIPE, channel, &attr);
    if (rc == RK_SUCCESS)
        rc = RK_MPI_VI_EnableChn(VI_PIPE, channel);
    if (rc != RK_SUCCESS)
        fprintf(stderr, "VI setup %s failed: %#x\n", devices[channel], (unsigned)rc);
    return rc == RK_SUCCESS;
}

static bool create_encoder(int channel, int width, int height, int fps, int rate)
{
    VENC_CHN_ATTR_S attr = {0};
    VENC_RECV_PIC_PARAM_S receive = {.s32RecvPicNum = -1};
    attr.stVencAttr.enType = RK_VIDEO_ID_AVC;
    attr.stVencAttr.enPixelFormat = RK_FMT_YUV420SP;
    attr.stVencAttr.u32Profile = H264E_PROFILE_HIGH;
    attr.stVencAttr.u32MaxPicWidth = attr.stVencAttr.u32PicWidth = attr.stVencAttr.u32VirWidth = width;
    attr.stVencAttr.u32MaxPicHeight = attr.stVencAttr.u32PicHeight = height;
    attr.stVencAttr.u32VirHeight = (height + 15) & ~15;
    attr.stVencAttr.bByFrame = RK_TRUE;
    attr.stVencAttr.u32StreamBufCnt = 4;
    attr.stVencAttr.u32BufSize = width * height * 3 / 2;
    attr.stGopAttr.enGopMode = VENC_GOPMODE_NORMALP;
    attr.stRcAttr.enRcMode = VENC_RC_MODE_H264CBR;
    attr.stRcAttr.stH264Cbr.u32Gop = fps;
    attr.stRcAttr.stH264Cbr.u32SrcFrameRateNum = fps;
    attr.stRcAttr.stH264Cbr.u32SrcFrameRateDen = 1;
    attr.stRcAttr.stH264Cbr.fr32DstFrameRateNum = fps;
    attr.stRcAttr.stH264Cbr.fr32DstFrameRateDen = 1;
    attr.stRcAttr.stH264Cbr.u32BitRate = rate;
    attr.stRcAttr.stH264Cbr.u32StatTime = 1;
    RK_S32 rc = RK_MPI_VENC_CreateChn(channel, &attr);
    if (rc != RK_SUCCESS) {
        fprintf(stderr, "VENC create ch%d failed: %#x\n", channel, (unsigned)rc);
        return false;
    }
    rc = RK_MPI_VENC_StartRecvFrame(channel, &receive);
    if (rc != RK_SUCCESS) {
        fprintf(stderr, "VENC start ch%d failed: %#x\n", channel, (unsigned)rc);
        RK_MPI_VENC_DestroyChn(channel);
        return false;
    }
    return true;
}

static void *capture_and_encode(void *argument)
{
    struct capture_route *route = argument;
    /* One credit unit per microsecond per target fps. Keep at most two real
     * frames of credit across irregular ISP output intervals; no frame is
     * queued waiting for a deadline or duplicated. */
    const RK_U64 frame_cost = 1000000ULL;
    const RK_U64 capacity = 2 * frame_cost;
    RK_U64 last_tick = 0, credit = frame_cost;
    bool checked = false;
    while (!atomic_load(&g_quit)) {
        VIDEO_FRAME_INFO_S frame = {0};
        if (RK_MPI_VI_GetChnFrame(VI_PIPE, route->channel, &frame, 50) != RK_SUCCESS) {
            atomic_fetch_add(&route->capture_timeout, 1);
            continue;
        }
        atomic_fetch_add(&route->got, 1);
        const RK_U64 now = TEST_COMM_GetNowUs();
        if (last_tick && now > last_tick) {
            RK_U64 elapsed = now - last_tick;
            if (elapsed > capacity / (unsigned)route->fps)
                credit = capacity;
            else {
                credit += elapsed * (unsigned)route->fps;
                if (credit > capacity)
                    credit = capacity;
            }
        }
        last_tick = now;
        if (!checked) {
            printf("VI_FRAME route=%d size=%ux%u stride=%ux%u pixel=%d\n", route->channel,
                   frame.stVFrame.u32Width, frame.stVFrame.u32Height,
                   frame.stVFrame.u32VirWidth, frame.stVFrame.u32VirHeight,
                   frame.stVFrame.enPixelFormat);
            checked = true;
        }
        if (frame.stVFrame.u32Width != (unsigned)route->width ||
            frame.stVFrame.u32Height != (unsigned)route->height ||
            frame.stVFrame.enPixelFormat != RK_FMT_YUV420SP) {
            fprintf(stderr, "Unexpected negotiated frame format on ch%d; aborting\n", route->channel);
            atomic_store(&g_quit, true);
        } else if (credit < frame_cost) {
            atomic_fetch_add(&route->skipped, 1);
        } else {
            credit -= frame_cost;
            VIDEO_FRAME_INFO_S encode_frame = frame;
            encode_frame.stVFrame.u64PTS = now;
            if (RK_MPI_VENC_SendFrame(route->channel, &encode_frame, 0) == RK_SUCCESS)
                atomic_fetch_add(&route->submitted, 1);
            else
                atomic_fetch_add(&route->send_failed, 1);
        }
        if (RK_MPI_VI_ReleaseChnFrame(VI_PIPE, route->channel, &frame) != RK_SUCCESS) {
            atomic_fetch_add(&route->release_failed, 1);
            atomic_store(&g_quit, true);
        }
    }
    return NULL;
}

static void report(const struct capture_route *route)
{
    printf("PIPE route=%d captured=%u limiter=%u venc_in=%u vi_timeout=%u send_failed=%u release_failed=%u\n",
           route->channel, atomic_load(&route->got), atomic_load(&route->skipped),
           atomic_load(&route->submitted), atomic_load(&route->capture_timeout),
           atomic_load(&route->send_failed), atomic_load(&route->release_failed));
}

static long number(const char *text, long min, long max)
{
    char *end;
    errno = 0;
    long n = strtol(text, &end, 10);
    return errno == 0 && end != text && !*end && n >= min && n <= max ? n : -1;
}

int main(int argc, char **argv)
{
    int width = 1920, height = 1200, fps = 65, rate = 12000;
    if (argc == 5) {
        width = (int)number(argv[1], 640, 1920);
        height = (int)number(argv[2], 400, 1200);
        fps = (int)number(argv[3], 30, 120);
        rate = (int)number(argv[4], 1000, 18000);
    }
    if ((argc != 1 && argc != 5) || width <= 0 || height <= 0 || fps <= 0 || rate <= 0 ||
        (width & 15) || (height & 1)) {
        fprintf(stderr, "Usage: %s [width height fps kbps] (width must be multiple of16 and height even)\n", argv[0]);
        return 2;
    }

    int result = 1;
    bool vis[2] = {false}, encs[2] = {false}, feeders_started[2] = {false}, sender_started = false;
    pthread_t feeders[2], sender;
    venc_ctx_t venc[2] = {{0, 0}, {1, 1}};
    struct wt_rtsp_owner owner = {.count = 2, .encoders = venc, .stop = ATOMIC_VAR_INIT(false)};
    struct capture_route routes[2] = {{0}};
    struct sigaction sa = {.sa_handler = stop_handler};
    sigemptyset(&sa.sa_mask);
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (RK_MPI_SYS_Init() != RK_SUCCESS)
        return 1;

    g_rtsplive = create_rtsp_demo(WT_RTSP_PORT);
    if (!g_rtsplive)
        goto cleanup;
    for (int i = 0; i < 2; ++i) {
        routes[i].channel = i;
        routes[i].width = width;
        routes[i].height = height;
        routes[i].fps = fps;
        char path[16];
        snprintf(path, sizeof(path), "/live/%d", i);
        g_rtsp_session[i] = rtsp_new_session(g_rtsplive, path);
        if (!g_rtsp_session[i] || rtsp_set_video(g_rtsp_session[i], RTSP_CODEC_ID_VIDEO_H264, NULL, 0) < 0)
            goto cleanup;
        rtsp_sync_video_ts(g_rtsp_session[i], rtsp_get_reltime(), rtsp_get_ntptime());
        if (!create_capture(i, width, height))
            goto cleanup;
        vis[i] = true;
        if (!create_encoder(i, width, height, fps, rate))
            goto cleanup;
        encs[i] = true;
        printf("ROUTE %s <- %s %dx%d H.264 target=%d fps kbps=%d\n", path, devices[i], width, height, fps, rate);
    }
    if (pthread_create(&sender, NULL, wt_rtsp_worker, &owner) != 0)
        goto cleanup;
    sender_started = true;
    for(int i=0;i<2;i++){
        MPP_CHN_S src={.enModId=RK_ID_VI,.s32DevId=VI_PIPE,.s32ChnId=i};
        MPP_CHN_S dst={.enModId=RK_ID_VENC,.s32DevId=0,.s32ChnId=i};
        if(RK_MPI_SYS_Bind(&src,&dst)!=RK_SUCCESS)goto cleanup;
        bound[i]=true;
    }
    puts("WT_READY");
    while (!signal_stop && !atomic_load(&g_quit)) {
        sleep(2);
        /* Encoder/RTSP owner reports actual output counters; VI feeds VENC directly. */
    }
    result = signal_stop && !atomic_load(&g_quit) ? 0 : 1;

cleanup:
    atomic_store(&g_quit, true);
    for(int i=0;i<2;i++)if(bound[i]){
        MPP_CHN_S src={.enModId=RK_ID_VI,.s32DevId=VI_PIPE,.s32ChnId=i};
        MPP_CHN_S dst={.enModId=RK_ID_VENC,.s32DevId=0,.s32ChnId=i};
        RK_MPI_SYS_UnBind(&src,&dst);
    }
    for (int i = 0; i < 2; ++i)
        if (feeders_started[i])
            pthread_join(feeders[i], NULL);
    atomic_store(&owner.stop, true);
    if (sender_started)
        pthread_join(sender, NULL);
    for (int i = 1; i >= 0; --i) {
        if (encs[i]) {
            RK_MPI_VENC_StopRecvFrame(i);
            RK_MPI_VENC_DestroyChn(i);
        }
        if (vis[i])
            RK_MPI_VI_DisableChn(VI_PIPE, i);
    }
    if (g_rtsplive)
        rtsp_del_demo(g_rtsplive);
    RK_MPI_SYS_Exit();
    return result;
}
