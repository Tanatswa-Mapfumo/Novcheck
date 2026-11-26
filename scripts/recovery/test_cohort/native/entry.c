/* Test-only actual CPython entry. No Python payload precedes source setup/ACK. */
#define PY_SSIZE_T_CLEAN
#include <Python.h>
#include "protocol.h"
#include <CommonCrypto/CommonDigest.h>
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

static struct nah_startup startup;
static int helper_installed = 0;
static int fixture_authorized = 0;

static PyObject *native_now(PyObject *self, PyObject *unused) {
    (void)self; (void)unused;
    return PyLong_FromUnsignedLongLong(nah_now_ns());
}

static PyObject *native_context(PyObject *self, PyObject *unused) {
    (void)self; (void)unused;
    PyObject *result = PyDict_New(), *fds = PyDict_New(), *paths = PyDict_New(), *digests = PyList_New(7);
    if (!result || !fds || !paths || !digests) goto failed;
    for (unsigned i = 0; i < 7; ++i) {
        char hex[65];
        for (unsigned j = 0; j < 32; ++j) (void)snprintf(hex + 2 * j, 3, "%02x", startup.digests[i][j]);
        PyObject *value = PyUnicode_FromString(hex);
        if (!value) goto failed;
        PyList_SET_ITEM(digests, i, value);
    }
    for (unsigned i = 1; i <= 7; ++i) {
        PyObject *key = PyLong_FromUnsignedLong(i), *value = PyLong_FromLong(startup.fds[i]);
        if (!key || !value || PyDict_SetItem(fds, key, value)) { Py_XDECREF(key); Py_XDECREF(value); goto failed; }
        Py_DECREF(key); Py_DECREF(value);
    }
    for (unsigned i = 1; i <= 6; ++i) {
        PyObject *key = PyLong_FromUnsignedLong(i), *value = PyUnicode_FromString(startup.paths[i]);
        if (!key || !value || PyDict_SetItem(paths, key, value)) { Py_XDECREF(key); Py_XDECREF(value); goto failed; }
        Py_DECREF(key); Py_DECREF(value);
    }
    PyObject *role = PyLong_FromUnsignedLong(startup.role);
    PyObject *outer = PyLong_FromUnsignedLongLong(startup.outer_deadline_ns);
    Dl_info library;
    const char *origin = dladdr((const void *)&Py_InitializeFromConfig, &library) ? library.dli_fname : "";
    PyObject *libpython = PyUnicode_FromString(origin);
    PyObject *pid = PyLong_FromLong(getpid()), *parent_pid = PyLong_FromLong(getppid());
    if (!role || !outer || !libpython || !pid || !parent_pid ||
        PyDict_SetItemString(result, "pid", pid) || PyDict_SetItemString(result, "parent_pid", parent_pid) ||
        PyDict_SetItemString(result, "role", role) ||
        PyDict_SetItemString(result, "outer_deadline_ns", outer) ||
        PyDict_SetItemString(result, "libpython_origin", libpython) ||
        PyDict_SetItemString(result, "fds", fds) || PyDict_SetItemString(result, "paths", paths) ||
        PyDict_SetItemString(result, "digests", digests)) {
        Py_XDECREF(role); Py_XDECREF(outer); Py_XDECREF(libpython); Py_XDECREF(pid); Py_XDECREF(parent_pid); goto failed;
    }
    Py_DECREF(role); Py_DECREF(outer); Py_DECREF(libpython); Py_DECREF(pid); Py_DECREF(parent_pid);
    Py_DECREF(fds); Py_DECREF(paths); Py_DECREF(digests);
    return result;
failed:
    Py_XDECREF(result); Py_XDECREF(fds); Py_XDECREF(paths); Py_XDECREF(digests);
    return NULL;
}

static PyObject *mark_installed(PyObject *self, PyObject *unused) {
    (void)self; (void)unused;
    if (helper_installed) return PyErr_Format(PyExc_RuntimeError, "helper already installed");
    helper_installed = 1;
    Py_RETURN_NONE;
}

static PyObject *begin_launch(PyObject *self, PyObject *args) {
    (void)self;
    unsigned long long deadline; uint64_t generation;
    if (!PyArg_ParseTuple(args, "K", &deadline)) return NULL;
    if (nah_begin_launch((uint64_t)deadline, &generation)) return PyErr_Format(PyExc_RuntimeError, "invalid native launch deadline");
    return PyLong_FromUnsignedLongLong(generation);
}

static PyObject *finish_launch(PyObject *self, PyObject *args) {
    (void)self;
    unsigned long long generation;
    if (!PyArg_ParseTuple(args, "K", &generation)) return NULL;
    if (nah_finish_launch((uint64_t)generation)) return PyErr_Format(PyExc_RuntimeError, "foreign launch generation");
    Py_RETURN_NONE;
}

static PyObject *record_wait(PyObject *self, PyObject *args) {
    (void)self;
    int requested, options, observed, status;
    if (!PyArg_ParseTuple(args, "iiii", &requested, &options, &observed, &status)) return NULL;
    /* After a consuming wait, an observer error must never reach an original
     * caller as an exception that could make it signal the already-reaped PID. */
    if (nah_record_wait(requested, options, observed, status)) _exit(71);
    Py_RETURN_NONE;
}

static int parse_digest(const char *text, unsigned char out[32]) {
    if (strlen(text) != 64) return -1;
    for (unsigned i = 0; i < 32; ++i) {
        unsigned value = 0;
        for (unsigned j = 0; j < 2; ++j) {
            unsigned char c = (unsigned char)text[2 * i + j];
            if (c >= '0' && c <= '9') value = (value << 4) | (c - '0');
            else if (c >= 'a' && c <= 'f') value = (value << 4) | (c - 'a' + 10);
            else return -1;
        }
        out[i] = (unsigned char)value;
    }
    return 0;
}

static PyObject *accept_child(PyObject *self, PyObject *args) {
    (void)self;
    int ready, ack, pid, role; const char *birth_text, *argv_text;
    unsigned long long deadline; unsigned char birth[32], argv[32];
    if (!PyArg_ParseTuple(args, "iiiissK", &ready, &ack, &pid, &role,
        &birth_text, &argv_text, &deadline)) return NULL;
    uint64_t now = nah_now_ns();
    if (role < 1 || role > 7 || parse_digest(birth_text, birth) || parse_digest(argv_text, argv) ||
        deadline <= now || deadline > startup.outer_deadline_ns || deadline - now > 5000000000ULL)
        return PyErr_Format(PyExc_ValueError, "invalid fixed child handshake");
    int result;
    Py_BEGIN_ALLOW_THREADS
    result = nah_parent_exchange(ready, ack, (pid_t)pid, (uint32_t)role,
        startup.digests[NAH_RUN], birth, argv, startup.digests[NAH_HELPER], (uint64_t)deadline);
    Py_END_ALLOW_THREADS
    if (result) Py_RETURN_FALSE;
    Py_RETURN_TRUE;
}

static PyObject *raw_waitpid(PyObject *self, PyObject *args) {
    (void)self;
    int pid, options, status = 0, saved_errno; pid_t observed;
    if (!PyArg_ParseTuple(args, "ii", &pid, &options)) return NULL;
    do {
        Py_BEGIN_ALLOW_THREADS
        observed = waitpid((pid_t)pid, &status, options);
        saved_errno = errno;
        Py_END_ALLOW_THREADS
        if (observed < 0 && saved_errno == EINTR && PyErr_CheckSignals()) return NULL;
    } while (observed < 0 && saved_errno == EINTR);
    if (observed < 0) { errno = saved_errno; return PyErr_SetFromErrno(PyExc_OSError); }
    return Py_BuildValue("(ii)", (int)observed, status);
}

static PyObject *authorize_fixture(PyObject *self, PyObject *unused) {
    (void)self; (void)unused;
    if (fixture_authorized || helper_installed) return PyErr_Format(PyExc_RuntimeError, "fixed fixture authority unavailable");
    fixture_authorized = 1;
    Py_RETURN_NONE;
}

static PyObject *stall_preexec(PyObject *self, PyObject *unused) {
    (void)self; (void)unused;
    if (!fixture_authorized) return PyErr_Format(PyExc_RuntimeError, "unregistered pre-exec fixture");
    (void)signal(SIGALRM, SIG_DFL);
    (void)alarm(3);
    /* The public evidence endpoint is explicitly retained by this fixed fork.
     * It does not depend on CPython's ordering of private close-fds work. */
    char line[256];
    int size = snprintf(line, sizeof(line), "{\"event\":\"FIXED_PREEXEC_STALL\",\"pid\":%ld,\"first\":%llu}\n",
        (long)getpid(), (unsigned long long)(nah_now_ns() + 3000000000ULL));
    if (size > 0 && (size_t)size < sizeof(line)) (void)write(startup.fds[NAH_EVIDENCE], line, (size_t)size);
    for (;;) pause();
    Py_RETURN_NONE;
}

static PyObject *hold_gil(PyObject *self, PyObject *unused) {
    (void)self; (void)unused;
    if (!fixture_authorized) return PyErr_Format(PyExc_RuntimeError, "unregistered held-GIL fixture");
    (void)nah_event("FIXED_HELD_GIL", nah_now_ns(), 10);
    /* This PyCFunction deliberately never releases the actual Python GIL. */
    (void)sleep(10);
    Py_RETURN_NONE;
}

static PyMethodDef methods[] = {
    {"context", native_context, METH_NOARGS, "Public capability context; never a private pin."},
    {"now_ns", native_now, METH_NOARGS, "Native monotonic clock."},
    {"mark_installed", mark_installed, METH_NOARGS, "One mandatory helper installation."},
    {"begin_launch", begin_launch, METH_VARARGS, "Arm a bounded native launch interval."},
    {"finish_launch", finish_launch, METH_VARARGS, "Finish only that native generation."},
    {"record_wait", record_wait, METH_VARARGS, "Append only the actual consuming wait tuple."},
    {"raw_waitpid", raw_waitpid, METH_VARARGS, "One real kernel wait; no replacement reaper."},
    {"accept_child", accept_child, METH_VARARGS, "Private native child READY/ACK exchange."},
    {"authorize_stall_fixture", authorize_fixture, METH_NOARGS, "Fixed startup qualification only."},
    {"stall_preexec", stall_preexec, METH_NOARGS, "Non-returning self-expiring constructor fixture."},
    {"hold_gil_fixture", hold_gil, METH_NOARGS, "Fixed held-GIL qualification; no release macro."},
    {NULL, NULL, 0, NULL}
};

static struct PyModuleDef module = {
    PyModuleDef_HEAD_INIT, "_novcheck_cohort_native", NULL, -1, methods, NULL, NULL, NULL, NULL
};

PyMODINIT_FUNC PyInit__novcheck_cohort_native(void) { return PyModule_Create(&module); }

static int execute_helper(unsigned char *source) {
    PyObject *helper = PyModule_New("_novcheck_test_cohort");
    if (!helper) return -1;
    PyObject *globals = PyModule_GetDict(helper);
    PyObject *filename = PyUnicode_FromString(startup.paths[3]);
    if (!filename || PyDict_SetItemString(globals, "__file__", filename) ||
        PyDict_SetItemString(globals, "__builtins__", PyEval_GetBuiltins()) ||
        PyDict_SetItemString(PyImport_GetModuleDict(), "_novcheck_test_cohort", helper)) {
        Py_XDECREF(filename); Py_DECREF(helper); return -1;
    }
    Py_DECREF(filename);
    PyObject *code = Py_CompileStringExFlags((const char *)source, startup.paths[3], Py_file_input, NULL, -1);
    if (!code) { Py_DECREF(helper); return -1; }
    PyObject *evaluated = PyEval_EvalCode(code, globals, globals);
    Py_DECREF(code);
    if (!evaluated) { Py_DECREF(helper); return -1; }
    Py_DECREF(evaluated);
    PyObject *install = PyDict_GetItemString(globals, "install");
    PyObject *result = install && PyCallable_Check(install) ? PyObject_CallNoArgs(install) : NULL;
    int valid = result && helper_installed;
    Py_XDECREF(result); Py_DECREF(helper);
    return valid ? 0 : -1;
}

int main(int argc, char **argv) {
    const char *value = getenv("NOVCHECK_COHORT_STARTUP_FD");
    char *end = NULL;
    if (!value || !*value) return 70;
    errno = 0;
    long fd = strtol(value, &end, 10);
    if (errno || !end || *end || fd < 3 || fd > INT_MAX) return 70;
    if (nah_startup_read((int)fd, &startup) || nah_guardian_start(&startup)) return 70;
    unsigned char actual[32];
    if (nah_argv_digest(argc, argv, actual) || memcmp(actual, startup.digests[NAH_ARGV], 32)) return 70;
    char manifest[PATH_MAX];
    int length = snprintf(manifest, sizeof(manifest), "%s/runtime-manifest.json", startup.paths[2]);
    if (length < 0 || (size_t)length >= sizeof(manifest) ||
        nah_file_digest(manifest, actual) || memcmp(actual, startup.digests[NAH_ENVIRONMENT], 32)) return 70;
    unsigned char *helper = NULL; size_t helper_size = 0;
    if (nah_file_bytes(startup.paths[3], &helper, &helper_size) || helper_size > UINT32_MAX ||
        memchr(helper, 0, helper_size) || !CC_SHA256(helper, (CC_LONG)helper_size, actual) ||
        memcmp(actual, startup.digests[NAH_HELPER], 32)) return 70;
    if (PyImport_AppendInittab("_novcheck_cohort_native", PyInit__novcheck_cohort_native)) return 70;
    PyConfig config;
    PyConfig_InitPythonConfig(&config);
    PyStatus status = PyConfig_SetBytesString(&config, &config.program_name, argv[0]);
    if (!PyStatus_Exception(status)) status = PyConfig_SetBytesArgv(&config, argc, argv);
    if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) return 70;
    if (execute_helper(helper)) { if (PyErr_Occurred()) PyErr_Print(); return 70; }
    free(helper);
    if (nah_exchange_startup(&startup) || nah_finish_launch(0)) return 70;
    if (nah_event("PAYLOAD_AUTHORIZED", startup.role, 0)) return 70;
    return Py_RunMain();
}
