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
    if (!pts || pts <= stats->last_pts) {
        RK_U64 now = TEST_COMM_GetNowUs();
        pts = now > stats->last_pts ? now : stats->last_pts + 1;
        ++stats->pts_adjusted;
    }
    stats->last_pts = pts;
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
