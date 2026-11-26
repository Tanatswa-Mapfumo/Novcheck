#include "protocol.h"
#include <CommonCrypto/CommonDigest.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <mach/mach_time.h>
#include <poll.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <unistd.h>

struct cursor { const unsigned char *bytes; size_t length; size_t offset; };

static int take(struct cursor *cursor, void *out, size_t count) {
    if (count > cursor->length - cursor->offset) return -1;
    memcpy(out, cursor->bytes + cursor->offset, count);
    cursor->offset += count;
    return 0;
}

static int u32(struct cursor *cursor, uint32_t *out) {
    unsigned char bytes[4];
    if (take(cursor, bytes, 4)) return -1;
    *out = ((uint32_t)bytes[0] << 24) | ((uint32_t)bytes[1] << 16) |
           ((uint32_t)bytes[2] << 8) | (uint32_t)bytes[3];
    return 0;
}

static int u64(struct cursor *cursor, uint64_t *out) {
    uint32_t high, low;
    if (u32(cursor, &high) || u32(cursor, &low)) return -1;
    *out = ((uint64_t)high << 32) | low;
    return 0;
}

static void put32(unsigned char *out, uint32_t value) {
    for (unsigned i = 0; i < 4; ++i) out[i] = (unsigned char)(value >> (24 - 8 * i));
}

uint64_t nah_now_ns(void) {
    mach_timebase_info_data_t scale;
    if (mach_timebase_info(&scale) != KERN_SUCCESS || scale.denom == 0) _exit(71);
    return (uint64_t)(((__uint128_t)mach_absolute_time() * scale.numer) / scale.denom);
}

static int utf8_path(const unsigned char *bytes, size_t length) {
    if (!length || bytes[0] != '/' || memchr(bytes, 0, length)) return -1;
    size_t start = 1;
    for (size_t end = 1; end <= length; ++end) {
        if (end == length || bytes[end] == '/') {
            size_t size = end - start;
            if ((size == 1 && bytes[start] == '.') ||
                (size == 2 && bytes[start] == '.' && bytes[start + 1] == '.')) return -1;
            start = end + 1;
        }
    }
    for (size_t i = 0; i < length;) {
        uint32_t value = bytes[i++];
        if (value < 128) continue;
        unsigned following;
        uint32_t minimum;
        if (value >= 0xc2 && value <= 0xdf) { following = 1; minimum = 0x80; value &= 0x1f; }
        else if (value >= 0xe0 && value <= 0xef) { following = 2; minimum = 0x800; value &= 0xf; }
        else if (value >= 0xf0 && value <= 0xf4) { following = 3; minimum = 0x10000; value &= 7; }
        else return -1;
        if (following > length - i) return -1;
        for (unsigned j = 0; j < following; ++j) {
            if ((bytes[i] & 0xc0) != 0x80) return -1;
            value = (value << 6) | (bytes[i++] & 0x3f);
        }
        if (value < minimum || value > 0x10ffff || (value >= 0xd800 && value <= 0xdfff)) return -1;
    }
    return 0;
}

static int validate_descriptor(struct nah_startup *s, unsigned kind, int capability) {
    int fd = s->fds[kind];
    if (kind == NAH_LIFETIME && s->role == NAH_COORDINATOR) {
        return fd == -1 && !s->devices[kind] && !s->inodes[kind] ? 0 : -1;
    }
    struct stat information;
    int flags = fcntl(fd, F_GETFL);
    if (fd < 3 || flags < 0 || (flags & O_NONBLOCK) || fstat(fd, &information)) return -1;
    if ((uint64_t)information.st_dev != s->devices[kind] ||
        (uint64_t)information.st_ino != s->inodes[kind]) return -1;
    int mode = flags & O_ACCMODE;
    if (kind == NAH_LOCK) {
        if (!S_ISREG(information.st_mode) || mode != O_RDWR || flock(fd, LOCK_EX | LOCK_NB)) return -1;
    } else if (kind == NAH_CAPABILITY) {
        if (fd != capability || !S_ISREG(information.st_mode) || mode != O_RDONLY) return -1;
    } else if (kind == NAH_EVIDENCE) {
        if (!S_ISREG(information.st_mode) || mode != O_WRONLY || !(flags & O_APPEND)) return -1;
    } else {
        int expected = (kind == NAH_READY || kind == NAH_LIFETIME) ? O_WRONLY : O_RDONLY;
        if (!S_ISFIFO(information.st_mode) || mode != expected) return -1;
    }
    for (unsigned previous = 1; previous < kind; ++previous) {
        if (s->fds[previous] == fd) return -1;
        if (s->fds[previous] >= 0 && s->devices[previous] == s->devices[kind] &&
            s->inodes[previous] == s->inodes[kind]) return -1;
    }
    return 0;
}

int nah_startup_read(int fd, struct nah_startup *out) {
    struct stat information;
    int flags = fcntl(fd, F_GETFL);
    if (fd < 3 || flags < 0 || (flags & O_ACCMODE) != O_RDONLY ||
        fstat(fd, &information) || !S_ISREG(information.st_mode) ||
        information.st_size < 16 || information.st_size > NAH_FRAME_MAX) return -1;
    size_t size = (size_t)information.st_size;
    unsigned char *bytes = malloc(size);
    if (!bytes) return -1;
    size_t offset = 0;
    while (offset < size) {
        ssize_t count = pread(fd, bytes + offset, size - offset, (off_t)offset);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) { free(bytes); return -1; }
        offset += (size_t)count;
    }
    struct cursor cursor = {bytes, size, 0};
    unsigned char magic[8]; uint32_t version, length, count;
    memset(out, 0, sizeof(*out));
    for (unsigned i = 0; i < 8; ++i) out->fds[i] = -1;
    int result = -1;
    if (take(&cursor, magic, 8) || memcmp(magic, "NVCHKCF1", 8) ||
        u32(&cursor, &version) || version != 1 || u32(&cursor, &length) || length != size - 16 ||
        u32(&cursor, &out->role) || out->role < 1 || out->role > 7 ||
        take(&cursor, out->digests, sizeof(out->digests)) ||
        u64(&cursor, &out->outer_deadline_ns) || u64(&cursor, &out->startup_deadline_ns) ||
        !out->startup_deadline_ns || out->startup_deadline_ns > out->outer_deadline_ns ||
        nah_now_ns() >= out->startup_deadline_ns || u32(&cursor, &count) || count != 7) goto done;
    for (unsigned expected = 1; expected <= 7; ++expected) {
        uint32_t kind, number;
        if (u32(&cursor, &kind) || kind != expected || u32(&cursor, &number) ||
            u64(&cursor, &out->devices[kind]) || u64(&cursor, &out->inodes[kind])) goto done;
        if (number == UINT32_MAX && kind == NAH_LIFETIME && out->role == NAH_COORDINATOR) out->fds[kind] = -1;
        else if (number > INT_MAX) goto done;
        else out->fds[kind] = (int)number;
        if (validate_descriptor(out, kind, fd)) goto done;
    }
    if (u32(&cursor, &count) || count != 6) goto done;
    for (unsigned expected = 1; expected <= 6; ++expected) {
        uint32_t kind, path_size;
        if (u32(&cursor, &kind) || kind != expected || u32(&cursor, &path_size) ||
            path_size > cursor.length - cursor.offset) goto done;
        out->paths[kind] = calloc((size_t)path_size + 1, 1);
        if (!out->paths[kind] || take(&cursor, out->paths[kind], path_size) ||
            utf8_path((unsigned char *)out->paths[kind], path_size)) goto done;
    }
    if (cursor.offset != cursor.length) goto done;
    result = 0;
done:
    free(bytes);
    return result;
}

int nah_argv_digest(int argc, char **argv, unsigned char digest[32]) {
    CC_SHA256_CTX context; unsigned char number[4];
    if (argc < 1 || !CC_SHA256_Init(&context)) return -1;
    put32(number, (uint32_t)argc);
    if (!CC_SHA256_Update(&context, number, 4)) return -1;
    for (int i = 0; i < argc; ++i) {
        size_t length = strlen(argv[i]);
        if (length > UINT32_MAX) return -1;
        put32(number, (uint32_t)length);
        if (!CC_SHA256_Update(&context, number, 4) || !CC_SHA256_Update(&context, argv[i], (CC_LONG)length)) return -1;
    }
    return CC_SHA256_Final(digest, &context) ? 0 : -1;
}

int nah_file_bytes(const char *path, unsigned char **out, size_t *size) {
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    struct stat information;
    if (fd < 0) return -1;
    if (fstat(fd, &information) || !S_ISREG(information.st_mode) || information.st_size < 0 ||
        (uint64_t)information.st_size >= SIZE_MAX) { close(fd); return -1; }
    *size = (size_t)information.st_size;
    *out = calloc(*size + 1, 1);
    if (!*out) { close(fd); return -1; }
    size_t offset = 0;
    while (offset < *size) {
        ssize_t count = read(fd, *out + offset, *size - offset);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) { close(fd); free(*out); *out = NULL; return -1; }
        offset += (size_t)count;
    }
    close(fd);
    return 0;
}

int nah_file_digest(const char *path, unsigned char digest[32]) {
    int fd = open(path, O_RDONLY | O_NOFOLLOW | O_CLOEXEC);
    struct stat information; unsigned char buffer[65536]; CC_SHA256_CTX context;
    if (fd < 0) return -1;
    if (fstat(fd, &information) || !S_ISREG(information.st_mode) || !CC_SHA256_Init(&context)) { close(fd); return -1; }
    for (;;) {
        ssize_t count = read(fd, buffer, sizeof(buffer));
        if (count < 0 && errno == EINTR) continue;
        if (count < 0) { close(fd); return -1; }
        if (!count) break;
        if (!CC_SHA256_Update(&context, buffer, (CC_LONG)count)) { close(fd); return -1; }
    }
    close(fd);
    return CC_SHA256_Final(digest, &context) ? 0 : -1;
}

static int transfer(int fd, unsigned char *bytes, size_t size, int writing, uint64_t deadline) {
    size_t offset = 0;
    while (offset < size) {
        uint64_t now = nah_now_ns();
        if (now >= deadline) return -1;
        int milliseconds = (int)((deadline - now) / 1000000ULL);
        if (milliseconds < 1) milliseconds = 1;
        struct pollfd endpoint = {fd, writing ? POLLOUT : POLLIN, 0};
        int ready = poll(&endpoint, 1, milliseconds);
        if (ready < 0 && errno == EINTR) continue;
        if (ready <= 0 || (endpoint.revents & (POLLERR | POLLNVAL))) return -1;
        ssize_t count = writing ? write(fd, bytes + offset, size - offset) : read(fd, bytes + offset, size - offset);
        if (count < 0 && errno == EINTR) continue;
        if (count <= 0) return -1;
        offset += (size_t)count;
    }
    return 0;
}

int nah_exchange_startup(const struct nah_startup *s) {
    unsigned char ready[144];
    memcpy(ready, "NVCHRDY1", 8);
    memcpy(ready + 8, s->digests[NAH_RUN], 32);
    memcpy(ready + 40, s->digests[NAH_BIRTH], 32);
    put32(ready + 72, (uint32_t)getpid()); put32(ready + 76, s->role);
    memcpy(ready + 80, s->digests[NAH_ARGV], 32);
    memcpy(ready + 112, s->digests[NAH_HELPER], 32);
    if (transfer(s->fds[NAH_READY], ready, sizeof(ready), 1, s->startup_deadline_ns)) return -1;
    unsigned char ack[72];
    if (transfer(s->fds[NAH_ACK], ack, sizeof(ack), 0, s->startup_deadline_ns) ||
        memcmp(ack, "NVCHKACK", 8) || memcmp(ack + 8, s->digests[NAH_RUN], 32) ||
        memcmp(ack + 40, s->digests[NAH_BIRTH], 32)) return -1;
    close(s->fds[NAH_READY]); close(s->fds[NAH_ACK]);
    return 0;
}

int nah_parent_exchange(int ready_fd, int ack_fd, pid_t pid, uint32_t role,
    const unsigned char run[32], const unsigned char birth[32],
    const unsigned char argv[32], const unsigned char helper[32], uint64_t deadline) {
    struct stat information;
    int read_flags = fcntl(ready_fd, F_GETFL), write_flags = fcntl(ack_fd, F_GETFL);
    if (ready_fd < 3 || ack_fd < 3 || ready_fd == ack_fd || pid <= 0 ||
        read_flags < 0 || write_flags < 0 || (read_flags & O_ACCMODE) != O_RDONLY ||
        (write_flags & O_ACCMODE) != O_WRONLY ||
        fstat(ready_fd, &information) || !S_ISFIFO(information.st_mode) ||
        fstat(ack_fd, &information) || !S_ISFIFO(information.st_mode)) return -1;
    int read_private = fcntl(ready_fd, F_DUPFD_CLOEXEC, 64);
    int write_private = fcntl(ack_fd, F_DUPFD_CLOEXEC, 64);
    if (read_private < 0 || write_private < 0) {
        if (read_private >= 0) close(read_private);
        if (write_private >= 0) close(write_private);
        return -1;
    }
    unsigned char actual[144], expected[144], ack[72];
    memcpy(expected, "NVCHRDY1", 8); memcpy(expected + 8, run, 32);
    memcpy(expected + 40, birth, 32); put32(expected + 72, (uint32_t)pid);
    put32(expected + 76, role); memcpy(expected + 80, argv, 32);
    memcpy(expected + 112, helper, 32);
    int result = transfer(read_private, actual, sizeof(actual), 0, deadline);
    if (!result && memcmp(actual, expected, sizeof(actual))) result = -1;
    if (!result) {
        memcpy(ack, "NVCHKACK", 8); memcpy(ack + 8, run, 32); memcpy(ack + 40, birth, 32);
        result = transfer(write_private, ack, sizeof(ack), 1, deadline);
    }
    close(read_private); close(write_private);
    return result;
}
