#ifndef NOVCHECK_COHORT_PROTOCOL_H
#define NOVCHECK_COHORT_PROTOCOL_H

#include <stdint.h>
#include <stddef.h>
#include <sys/types.h>

#define NAH_FRAME_MAX 65536U
#define NAH_COORDINATOR 1U
#define NAH_REPORT_LEAF 3U
#define NAH_LOCK 1U
#define NAH_LEASE 2U
#define NAH_LIFETIME 3U
#define NAH_READY 4U
#define NAH_ACK 5U
#define NAH_EVIDENCE 6U
#define NAH_CAPABILITY 7U
#define NAH_RUN 0U
#define NAH_BIRTH 1U
#define NAH_SOURCE 2U
#define NAH_ENVIRONMENT 3U
#define NAH_ARGV 4U
#define NAH_HELPER 5U
#define NAH_GUARD 6U

struct nah_startup {
    uint32_t role;
    unsigned char digests[7][32];
    uint64_t outer_deadline_ns;
    uint64_t startup_deadline_ns;
    int fds[8];
    uint64_t devices[8];
    uint64_t inodes[8];
    char *paths[7];
};

uint64_t nah_now_ns(void);
int nah_startup_read(int fd, struct nah_startup *out);
int nah_guardian_start(const struct nah_startup *startup);
int nah_begin_launch(uint64_t deadline_ns, uint64_t *generation);
int nah_finish_launch(uint64_t generation);
int nah_record_wait(pid_t requested, int options, pid_t observed, int status);
int nah_event(const char *event, uint64_t first, uint64_t second);
int nah_exchange_startup(const struct nah_startup *startup);
int nah_parent_exchange(int ready_fd, int ack_fd, pid_t pid, uint32_t role,
    const unsigned char run[32], const unsigned char birth[32],
    const unsigned char argv[32], const unsigned char helper[32], uint64_t deadline);
int nah_argv_digest(int argc, char **argv, unsigned char digest[32]);
int nah_file_bytes(const char *path, unsigned char **out, size_t *size);
int nah_file_digest(const char *path, unsigned char digest[32]);

#endif
