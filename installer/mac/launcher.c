/* LocalTC.app's own program (Contents/MacOS/LocalTC), built by tools/build_mac_app.py: the Python in
 * Contents/Resources/python, run inside it. Were it a script that starts python3.12, macOS would show python3.12 in the
 * Dock and the menu bar, and ask for the microphone and the keys in its name. */
#include <CoreFoundation/CoreFoundation.h>
#include <Python.h>
#include <limits.h>
#include <mach-o/dyld.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void say(CFStringRef text) {
    CFOptionFlags answer;
    CFUserNotificationDisplayAlert(0, kCFUserNotificationStopAlertLevel, NULL, NULL, NULL, CFSTR("LocalTC didn't start"),
                                   text, CFSTR("OK"), NULL, NULL, &answer);
}

static int fail(PyStatus status) {
    fprintf(stderr, "LocalTC: %s\n", status.err_msg ? status.err_msg : "Python didn't start");
    say(CFSTR("A part of the app is missing or damaged. Download LocalTC again."));
    return 1;
}

int main(int argc, char **argv) {
    char raw[PATH_MAX], exe[PATH_MAX], home[PATH_MAX], python[PATH_MAX];
    uint32_t size = sizeof raw;
    if (_NSGetExecutablePath(raw, &size) != 0 || realpath(raw, exe) == NULL) return 1;
    *strrchr(exe, '/') = '\0'; /* Contents/MacOS */
    *strrchr(exe, '/') = '\0'; /* Contents */
    if (snprintf(home, sizeof home, "%s/Resources/python", exe) >= (int)sizeof home ||
        snprintf(python, sizeof python, "%s/bin/python3.12", home) >= (int)sizeof python) return 1;

    PyPreConfig before;
    PyPreConfig_InitIsolatedConfig(&before);
    before.utf8_mode = 1; /* an app opened from the Finder has no locale */
    PyStatus status = Py_PreInitialize(&before);
    if (PyStatus_Exception(status)) return fail(status);

    PyConfig config;
    PyConfig_InitIsolatedConfig(&config); /* nothing from the environment or the pilot's own Python */
    config.write_bytecode = 0;            /* a file written into the app would break its signature */
    config.install_signal_handlers = 1;
    config.parse_argv = 0;
    status = PyConfig_SetBytesString(&config, &config.home, home);
    /* What Python starts a helper process with: python3.12, not a second LocalTC. */
    if (!PyStatus_Exception(status)) status = PyConfig_SetBytesString(&config, &config.program_name, python);
    if (!PyStatus_Exception(status)) status = PyConfig_SetBytesString(&config, &config.executable, python);
    if (!PyStatus_Exception(status)) status = PyConfig_SetBytesArgv(&config, argc, argv);
    if (!PyStatus_Exception(status)) status = PyConfig_SetBytesString(&config, &config.run_module, "localtc.macapp");
    if (!PyStatus_Exception(status)) status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) return fail(status);

    int code = Py_RunMain();
    if (code != 0 && argc == 1)
        say(CFSTR("Its log says why: Library > Application Support > LocalTC > logs, in your home folder."));
    return code;
}
