#include "protocol.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int lease_fd = -1;
static int evidence_fd = -1;
static int pin = -1;
static struct stat pin_identity;
static uint64_t outer_deadline;
static atomic_uint_fast64_t launch_deadline = 0;
static atomic_uint_fast64_t generation = 0;
static atomic_uint_fast64_t active_generation = 0;

int nah_event(const char *event, uint64_t first, uint64_t second) {
    char line[256];
    int size = snprintf(line, sizeof(line), "{\"event\":\"%s\",\"pid\":%ld,\"now_ns\":%llu,\"first\":%llu,\"second\":%llu}\n",
        event, (long)getpid(), (unsigned long long)nah_now_ns(),
        (unsigned long long)first, (unsigned long long)second);
    if (evidence_fd < 0 || size < 0 || (size_t)size >= sizeof(line)) return -1;
    ssize_t written;
    do { written = write(evidence_fd, line, (size_t)size); } while (written < 0 && errno == EINTR);
    return written == size ? 0 : -1;
}

static void *guardian(void *unused) {
    (void)unused;
    for (;;) {
        uint64_t now = nah_now_ns();
        uint64_t startup = atomic_load(&launch_deadline);
        struct stat information;
        if (pin >= 0 && (fstat(pin, &information) ||
            information.st_dev != pin_identity.st_dev || information.st_ino != pin_identity.st_ino)) {
            (void)nah_event("PIN_INVALID", 0, 0); _exit(71);
        }
        if (now >= outer_deadline || (startup && now >= startup)) {
            (void)nah_event(startup && now >= startup ? "STARTUP_DEADLINE" : "OUTER_DEADLINE", startup, outer_deadline);
            _exit(71);
        }
        struct pollfd lease = {lease_fd, POLLIN, 0};
        int result = poll(&lease, 1, 5);
        if (result < 0 && errno == EINTR) continue;
        if (result != 0) { (void)nah_event("LEASE_LOST", 0, 0); _exit(71); }
    }
    return NULL;
}

int nah_guardian_start(const struct nah_startup *s) {
    if (lease_fd >= 0) return -1;
    lease_fd = fcntl(s->fds[NAH_LEASE], F_DUPFD_CLOEXEC, 64);
    evidence_fd = fcntl(s->fds[NAH_EVIDENCE], F_DUPFD_CLOEXEC, 64);
    if (lease_fd < 0 || evidence_fd < 0) return -1;
    if (s->role != NAH_COORDINATOR) {
        pin = fcntl(s->fds[NAH_LIFETIME], F_DUPFD_CLOEXEC, 64);
        if (pin < 0 || fstat(pin, &pin_identity)) return -1;
    }
    outer_deadline = s->outer_deadline_ns;
    atomic_store(&launch_deadline, s->startup_deadline_ns);
    pthread_t thread;
    if (pthread_create(&thread, NULL, guardian, NULL) || pthread_detach(thread)) return -1;
    return nah_event("GUARDIAN_STARTED", s->role, s->role == NAH_COORDINATOR ? 0 : 1);
}

int nah_begin_launch(uint64_t deadline_ns, uint64_t *result) {
    uint64_t now = nah_now_ns();
    if (deadline_ns <= now || deadline_ns > outer_deadline || deadline_ns - now > 5000000000ULL) return -1;
    if (atomic_load(&active_generation)) return -1;
    *result = atomic_fetch_add(&generation, 1) + 1;
    atomic_store(&active_generation, *result);
    atomic_store(&launch_deadline, deadline_ns);
    return nah_event("LAUNCH_ARMED", *result, deadline_ns);
}

int nah_finish_launch(uint64_t supplied) {
    uint64_t active = atomic_load(&active_generation);
    if (supplied != active) return -1;
    if (active && !atomic_compare_exchange_strong(&active_generation, &active, 0)) return -1;
    atomic_store(&launch_deadline, 0);
    return nah_event("LAUNCH_FINISHED", supplied, 0);
}

int nah_record_wait(pid_t requested, int options, pid_t observed, int status) {
    if (requested <= 0 || observed < 0) return -1;
    char line[256];
    int size = snprintf(line, sizeof(line), "{\"event\":\"ACTUAL_WAIT\",\"pid\":%ld,\"requested\":%ld,\"options\":%d,\"observed\":%ld,\"status\":%d}\n",
        (long)getpid(), (long)requested, options, (long)observed, status);
    if (size < 0 || (size_t)size >= sizeof(line)) return -1;
    ssize_t written;
    do { written = write(evidence_fd, line, (size_t)size); } while (written < 0 && errno == EINTR);
    return written == size ? 0 : -1;
}
