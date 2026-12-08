/* Included by the preview sample after its media types and globals. */
struct wt_rtsp_owner {
    int count;
    const venc_ctx_t *encoders;
    atomic_bool stop;
};

struct wt_rtsp_stats {
    RK_U64 last_pts;
    unsigned copied, sent, bad_pack, release_errors, send_errors, pts_adjusted;
};

/* This event is encoder packet dequeue, never sensor exposure start/end. */
static void wt_metadata(int route, unsigned sequence, unsigned long long pts,
                        unsigned long long adjusted_pts, size_t bytes,
                        const struct timespec *mono, const struct timespec *boot)
{
    static FILE *output;
    static bool initialized;
    static char boot_id[64] = "unknown";
    static unsigned long long start_ns;
    if (!initialized) {
        initialized = true;
        FILE *identity = fopen("/proc/sys/kernel/random/boot_id", "r");
        if (identity) { if (fgets(boot_id,sizeof(boot_id),identity)) boot_id[strcspn(boot_id,"\r\n")]=0; fclose(identity); }
        const char *path = getenv("WT_FRAME_METADATA");
        if (path && *path) {
            output = fopen(path, "wx");
            if (!output) { perror("WT_FRAME_METADATA"); atomic_store(&g_quit, true); return; }
            setvbuf(output, NULL, _IOLBF, 0);
        }
    }
    if (!output) return;
    const unsigned long long m = (unsigned long long)mono->tv_sec*1000000000ULL+mono->tv_nsec;
    const unsigned long long b = (unsigned long long)boot->tv_sec*1000000000ULL+boot->tv_nsec;
    if (!start_ns) start_ns=m;
    if (m-start_ns>60000000000ULL) { fclose(output);output=NULL;return; }
    int rc = fprintf(output,
        "{\"boot_id\":\"%s\",\"camera_id\":%d,\"sensor_binding\":\"%s\",\"encoded_sequence\":%u,"
        "\"encoder_pts_us\":%llu,\"encoder_pts_clock\":\"unverified\",\"rtsp_pts_us\":%llu,"
        "\"encoded_bytes\":%zu,\"encoder_dequeue_monotonic_ns\":%llu,\"encoder_dequeue_boottime_ns\":%llu,"
        "\"timestamp_event\":\"encoder_packet_dequeue\",\"capture_timestamp_ns\":null,"
        "\"exposure_start_ns\":null,\"exposure_end_ns\":null}\n",
        boot_id, route, route==0?"m00_b_ar0234 4-0010":"m01_b_ar0234 1-0010", sequence, pts, adjusted_pts, bytes, m, b);
    if (rc < 0) { perror("WT_METADATA_WRITE"); atomic_store(&g_quit, true); }
}

/* In-band SEI ties this metadata to the encoded picture, including recordings.
 * UUID: WTAR0234IMU00001. No camera exposure-event interpretation is made. */
static size_t wt_prepend_metadata(RK_U8 *data, size_t bytes, size_t capacity,
                                 int route, unsigned sequence, RK_U64 pts,
                                 const struct timespec *mono,const struct timespec *boot)
{
    static char imu[8192]="null", id[64]="unknown";
    static RK_U64 last_imu;
    RK_U64 now=(RK_U64)mono->tv_sec*1000000000ULL+mono->tv_nsec;
    if (!last_imu || now-last_imu>50000000ULL) {
        last_imu=now;
        const char *path=getenv("WT_IMU_STATUS");
        if(path){FILE *f=fopen(path,"r");if(f){size_t n=fread(imu,1,sizeof(imu)-1,f);imu[n]=0;fclose(f);if(!n||imu[0]!='{')strcpy(imu,"null");}}
        FILE *f=fopen("/proc/sys/kernel/random/boot_id","r");if(f){if(fgets(id,sizeof(id),f))id[strcspn(id,"\r\n")]=0;fclose(f);}
    }
    /* Keep this SEI below one RTP payload. IMU travels on its own TCP stream. */
    strcpy(imu,"null");
    char payload[12000];
    int n=snprintf(payload,sizeof(payload),"{\"kind\":\"wt-board-frame-v1\",\"boot_id\":\"%s\",\"camera_id\":%d,\"encoded_sequence\":%u,\"encoder_pts_us\":%llu,\"encoder_pts_event\":\"unverified\",\"encoder_dequeue_monotonic_ns\":%llu,\"encoder_dequeue_boottime_ns\":%llu,\"timestamp_event\":\"encoder_packet_dequeue\",\"exposure_rows_configured\":1464,\"exposure_start_ns\":null,\"exposure_end_ns\":null,\"imu\":%s}",id,route,sequence,(unsigned long long)pts,(unsigned long long)now,(unsigned long long)boot->tv_sec*1000000000ULL+boot->tv_nsec,imu);
    if(n<0 || n>=(int)sizeof(payload)){atomic_store(&g_quit,true);return bytes;}
    unsigned char rbsp[14000],nal[22000];size_t r=0,k=0;
    rbsp[r++]=5;size_t payload_size=16+(size_t)n;
    while(payload_size>=255){rbsp[r++]=255;payload_size-=255;}rbsp[r++]=payload_size;
    memcpy(rbsp+r,"WTAR0234IMU00001",16);r+=16;memcpy(rbsp+r,payload,n);r+=n;rbsp[r++]=0x80;
    nal[k++]=0;nal[k++]=0;nal[k++]=0;nal[k++]=1;nal[k++]=6;
    unsigned zeros=0;
    for(size_t j=0;j<r;j++){
        if(zeros>=2&&rbsp[j]<=3){nal[k++]=3;zeros=0;}
        nal[k++]=rbsp[j];zeros=rbsp[j]==0?zeros+1:0;
    }
    if(k>capacity-bytes){atomic_store(&g_quit,true);return bytes;}
    memmove(data+k,data,bytes);memcpy(data,nal,k);return bytes+k;
}

static void wt_send_frame(const venc_ctx_t *encoder, struct wt_rtsp_stats *stats,
                          RK_U8 *data, size_t capacity)
{
    VENC_PACK_S packs[8] = {0};
    VENC_STREAM_S stream = {0};
    size_t total = 0;
    RK_U64 pts = 0;
    stream.pstPack = packs;
    if (RK_MPI_VENC_GetStream(encoder->chn, &stream, 0) != RK_SUCCESS)
        return;
    struct timespec dequeue_mono, dequeue_boot;
    const unsigned encoded_sequence = stream.u32Seq;
    clock_gettime(CLOCK_MONOTONIC, &dequeue_mono);
    clock_gettime(CLOCK_BOOTTIME, &dequeue_boot);

    bool valid = stream.u32PackCount > 0 && stream.u32PackCount <= 8;
    for (RK_U32 i = 0; valid && i < stream.u32PackCount; ++i) {
        VENC_PACK_S *pack = &packs[i];
        RK_U64 size = pack->pMbBlk ? RK_MPI_MB_GetSize(pack->pMbBlk) : 0;
        const RK_U8 *base = pack->pMbBlk ? RK_MPI_MB_Handle2VirAddr(pack->pMbBlk) : NULL;
        if (!base || pack->u32Offset > size || !pack->u32Len ||
            pack->u32Len > size - pack->u32Offset || pack->u32Len > capacity - total) {
            valid = false;
            break;
        }
        memcpy(data + total, base + pack->u32Offset, pack->u32Len);
        total += pack->u32Len;
        if (!pts)
            pts = pack->u64PTS;
    }
    if (RK_MPI_VENC_ReleaseStream(encoder->chn, &stream) != RK_SUCCESS) {
        ++stats->release_errors;
        return;
    }
    if (!valid || !total) {
        ++stats->bad_pack;
        return;
    }
    ++stats->copied;
    RK_U64 raw_pts = pts;
    if (!pts || pts <= stats->last_pts) {
        RK_U64 now = TEST_COMM_GetNowUs();
        pts = now > stats->last_pts ? now : stats->last_pts + 1;
        ++stats->pts_adjusted;
    }
    stats->last_pts = pts;
    wt_metadata(encoder->grp, encoded_sequence, raw_pts, pts, total, &dequeue_mono, &dequeue_boot);
    total=wt_prepend_metadata(data,total,capacity,encoder->grp,encoded_sequence,raw_pts,&dequeue_mono,&dequeue_boot);
    if (rtsp_tx_video(g_rtsp_session[encoder->grp], data, (int)total, pts) < 0)
        ++stats->send_errors;
    else
        ++stats->sent;
}

/* No VENC buffer is held while writing sockets. No other thread may call an
 * RTSP API until this owner is joined. Round robin avoids blocking one route
 * behind a VENC wait on the other route. */
static void *wt_rtsp_worker(void *arg)
{
    struct wt_rtsp_owner *owner = arg;
    struct wt_rtsp_stats stats[MAX_VPSS_GRP] = {{0}};
    const size_t capacity = 4U * 1024U * 1024U;
    RK_U8 *data = malloc(capacity);
    RK_U64 last_report = TEST_COMM_GetNowUs();
    if (!data) {
        fprintf(stderr, "RTSP scratch allocation failed\n");
        g_quit = RK_TRUE;
        return NULL;
    }
    while (!atomic_load(&owner->stop)) {
        rtsp_do_event(g_rtsplive);
        for (int i = 0; i < owner->count; ++i)
            wt_send_frame(&owner->encoders[i], &stats[i], data, capacity);
        RK_U64 now = TEST_COMM_GetNowUs();
        if (now - last_report >= 3000000) {
            for (int i = 0; i < owner->count; ++i) {
                fprintf(stderr, "WT_RTSP route=%d copied=%u submitted=%u invalid=%u release_err=%u tx_err=%u pts_adjust=%u\n",
                        owner->encoders[i].grp, stats[i].copied, stats[i].sent,
                        stats[i].bad_pack, stats[i].release_errors,
                        stats[i].send_errors, stats[i].pts_adjusted);
            }
            last_report = now;
        }
        usleep(1000);
    }
    free(data);
    return NULL;
}
