/* Rockchip librtsp assumes send() writes its entire TCP segment. With the
 * single RTSP owner, complete it before another header can be sent. If TCP
 * cannot accept the segment in time, close the session rather than corrupt it.
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/socket.h>
#include <time.h>

#ifndef WT_RTSP_PORT
#define WT_RTSP_PORT 8554
#endif
#define SEND_DEADLINE_MS 1000

ssize_t __real_send(int, const void *, size_t, int);
int __real_bind(int, const struct sockaddr *, socklen_t);

static int64_t now_ms(void)
{
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t) != 0)
        return -1;
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

ssize_t __wrap_send(int fd, const void *buf, size_t size, int flags)
{
    const unsigned char *data = buf;
    size_t written = 0;
    int64_t start = now_ms();
    int saved = ETIMEDOUT;
    while (written < size && start >= 0) {
        int64_t now = now_ms();
        if (now < 0 || now - start >= SEND_DEADLINE_MS)
            break;
        ssize_t n = __real_send(fd, data + written, size - written,
                                flags | MSG_DONTWAIT | MSG_NOSIGNAL);
        if (n > 0) {
            written += (size_t)n;
            continue;
        }
        if (n == 0) {
            saved = EPIPE;
            break;
        }
        if (errno == EINTR)
            continue;
        if (errno != EAGAIN && errno != EWOULDBLOCK) {
            saved = errno;
            break;
        }
        struct pollfd pfd = { .fd = fd, .events = POLLOUT };
        int ready = poll(&pfd, 1, (int)(SEND_DEADLINE_MS - (now - start)));
        if (ready < 0 && errno == EINTR)
            continue;
        if (ready <= 0)
            break;
        if (!(pfd.revents & POLLOUT)) {
            saved = EPIPE;
            break;
        }
    }
    if (written == size)
        return (ssize_t)size;
    /* Even a zero-byte failure may follow a successfully sent '$' header. */
    fprintf(stderr, "WT_TCP_FAILURE fd=%d written=%zu size=%zu errno=%d elapsed_ms=%lld\n", fd, written, size, saved, (long long)(now_ms()-start));
    shutdown(fd, SHUT_RDWR);
    errno = saved;
    return -1;
}

int __wrap_bind(int fd, const struct sockaddr *addr, socklen_t length)
{
    if (length == sizeof(struct sockaddr_in) && addr->sa_family == AF_INET) {
        struct sockaddr_in local = *(const struct sockaddr_in *)addr;
        if (local.sin_port == htons(WT_RTSP_PORT) &&
            local.sin_addr.s_addr == htonl(INADDR_ANY)) {
            local.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
            return __real_bind(fd, (const struct sockaddr *)&local, length);
        }
    }
    return __real_bind(fd, addr, length);
}
