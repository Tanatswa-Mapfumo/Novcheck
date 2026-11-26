#include <errno.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

int main(int argc, char **argv) {
    if (argc != 2) return 96;
    if (strcmp(argv[1], "success") == 0) { puts("TOOL_OK"); return 0; }
    if (strcmp(argv[1], "exit7") == 0) { puts("TOOL_EXIT7"); return 7; }
    if (strcmp(argv[1], "deny_fork") == 0) {
        errno = 0;
        pid_t child = fork();
        if (child == -1 && errno == EPERM) { puts("FORK_DENIED"); return 0; }
        if (child == 0) _exit(0);
        if (child > 0) { int status; (void)waitpid(child, &status, 0); }
        return 98;
    }
    if (strcmp(argv[1], "deny_spawn") == 0) {
        pid_t child = 0;
        char *const args[] = {"/usr/bin/true", NULL};
        int error = posix_spawn(&child, args[0], NULL, NULL, args, environ);
        if (error == EPERM) { puts("SPAWN_DENIED"); return 0; }
        if (error == 0) { int status; (void)waitpid(child, &status, 0); }
        return 98;
    }
    if (strcmp(argv[1], "resist_term") == 0) {
        (void)signal(SIGTERM, SIG_IGN);
        puts("TOOL_WAIT"); fflush(stdout);
        for (;;) pause();
    }
    return 96;
}
