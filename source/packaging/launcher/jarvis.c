/* JARVIS.exe: hosts the bundled Python (runtime\python312.dll) and starts JARVIS inside this process. */
#include <windows.h>
#include <shellapi.h>
#include <wchar.h>

typedef int (*main_fn)(int, wchar_t **);

static int fail(const wchar_t *text) {
    MessageBoxW(NULL, text, L"JARVIS", MB_ICONERROR);
    return 1;
}

int WINAPI wWinMain(HINSTANCE me, HINSTANCE prev, PWSTR cmd, int show) {
    wchar_t dir[32768], path[32768];
    DWORD n = GetModuleFileNameW(NULL, dir, 32700);
    wchar_t *cut = n ? wcsrchr(dir, L'\\') : NULL;
    if (!cut) return fail(L"JARVIS couldn't find its own folder.");
    *cut = 0;
    SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS); /* never load DLLs from the current folder or PATH */
    swprintf(path, 32768, L"%ls\\runtime\\python312.dll", dir);
    if (GetFileAttributesW(path) == INVALID_FILE_ATTRIBUTES)
        return fail(L"The \"runtime\" folder is missing.\n\nExtract the whole ZIP first, then start JARVIS.exe from the extracted folder.");
    HMODULE py = LoadLibraryExW(path, NULL, LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR | LOAD_LIBRARY_SEARCH_DEFAULT_DIRS);
    main_fn run = py ? (main_fn)(void *)GetProcAddress(py, "Py_Main") : NULL;
    if (!run) return fail(L"JARVIS couldn't load its runtime. Extract the ZIP again to a new folder. It needs 64-bit Windows 10 or 11.");

    int argc = 0, k = 0;
    wchar_t **argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    wchar_t **a = HeapAlloc(GetProcessHeap(), HEAP_ZERO_MEMORY, sizeof(*a) * (argc + 8));
    if (!argv || !a) return fail(L"JARVIS couldn't start.");
    a[k++] = argv[0];
    a[k++] = L"-I"; /* isolated: ignores Python settings and packages elsewhere on this computer */
    a[k++] = L"-B";
    a[k++] = L"-X"; a[k++] = L"utf8";
    a[k++] = L"-m"; a[k++] = L"jarvis_app";
    for (int i = 1; i < argc; i++) a[k++] = argv[i];
    int code = run(k, a);
    if (code) fail(L"JARVIS stopped because of a problem.\n\nThe log is in %LOCALAPPDATA%\\JARVIS\\logs. documentation\\TROUBLESHOOTING.md can help.");
    return code;
}
