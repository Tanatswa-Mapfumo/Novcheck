/* macOS private-alpha child guard. No Python API or GIL dependency.
 * sandbox_init is deprecated by Apple; fail closed if it is unavailable.
 */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sandbox.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>

static atomic_int installed = 0;

static void *monitor_lease(void *argument) {
    int descriptor = *(int *)argument;
    free(argument);
    char byte;
    ssize_t count;
    do {
        count = read(descriptor, &byte, 1);
    } while (count < 0 && errno == EINTR);
    /* The private protocol sends no bytes. EOF, error or unexpected data all
     * mean the independent owner lease is lost; never enter Python here. */
    _exit(71);
    return NULL;
}

int novcheck_guard_is_ready(void) {
    return atomic_load(&installed) == 1;
}

int novcheck_guard_install(int descriptor) {
    struct stat information;
    int flags = fcntl(descriptor, F_GETFL);
    if (flags < 0 || fstat(descriptor, &information) != 0 ||
        !S_ISFIFO(information.st_mode) || (flags & O_ACCMODE) != O_RDONLY ||
        (flags & O_NONBLOCK)) {
        return EBADF;
    }
    int expected = 0;
    if (!atomic_compare_exchange_strong(&installed, &expected, -1)) {
        return EALREADY;
    }
    int *lease = malloc(sizeof(*lease));
    if (lease == NULL) {
        return ENOMEM;
    }
    *lease = descriptor;
    char *error = NULL;
    int result = sandbox_init(
        "(version 1)(allow default)(deny process-fork)(deny process-exec)",
        0, &error);
    if (error != NULL) {
        sandbox_free_error(error);
    }
    if (result != 0) {
        free(lease);
        return EPERM;
    }
    pthread_t monitor;
    result = pthread_create(&monitor, NULL, monitor_lease, lease);
    if (result != 0) {
        free(lease);
        return result;
    }
    result = pthread_detach(monitor);
    if (result != 0) {
        return result;
    }
    atomic_store(&installed, 1);
    return 0;
}
