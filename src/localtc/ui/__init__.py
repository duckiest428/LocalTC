"""The LocalTC app: a window with the radio log, flight plan, settings, map and airport lookup.

The page is plain HTML/JS (``ui/static``) served on 127.0.0.1 by ``ui.server`` and shown in a
window of its own (pywebview: Edge WebView2 on Windows, WebKit on macOS), or in the default browser without it.
The flight runs in the same process as ``localtc run``, through ``app.run_session``.

    localtc app              # the window
    localtc app --browser    # in the default browser instead (development, or without WebView2)
"""

import asyncio
import logging
import os
import sys
import threading
import webbrowser
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger(__name__)

WINDOW_SIZE = (620, 860)
WINDOW_MIN = (460, 560)
POPOUT_SIZE = (620, 700)  # a view popped out into a window of its own
POPOUT_MIN = (360, 320)


def run_app(*, config_path: str | None = None, port: int | None = None, browser: bool = False,
            open_page: bool = True) -> int:
    from localtc.config import data_dir
    from localtc.ui.controller import AppController
    from localtc.ui.instance import Instance
    from localtc.ui.server import AppServer

    instance = Instance(data_dir())
    if not instance.acquire():
        # One app at a time: a second one answered the radio as well (two controllers at once).
        log.info("LocalTC is already running: bringing its window up")
        if not instance.show_running() and open_page and (url := instance.running_url()):
            webbrowser.open(url)
        print("LocalTC is already running")
        return 0
    controller = AppController(config_path=config_path)
    ready = threading.Event()
    stop: dict = {}
    box: dict = {}

    async def serve() -> None:
        loop = asyncio.get_running_loop()
        controller.attach(loop)
        server = AppServer(controller.routes(), controller.stream, controller.on_connect)
        await server.start(port if port is not None else controller.cfg.ui.port)
        box["url"] = server.url
        instance.publish(server.url)
        panel = None
        if controller.cfg.ui.panel_port and sys.platform != "darwin":  # (MSFS's: never on a Mac)
            # The sim's toolbar panel (simpkg/localtc-panel, for VR) looks for LocalTC here: a fixed port, 127.0.0.1 only.
            panel = AppServer(controller.routes(), controller.stream, controller.on_connect)
            try:
                await panel.start(controller.cfg.ui.panel_port)
                log.info("The sim's LocalTC panel at %sstatic/panel.html", panel.url)
                from localtc import simpkg

                if controller.cfg.ui.sim_panel:  # its button on the sim's toolbar (from the sim's next start)
                    # (An update waits for a start with the sim closed: it has the panel's files loaded)
                    from localtc.app import msfs_running

                    await asyncio.to_thread(simpkg.install_panel, sim_running=await asyncio.to_thread(msfs_running))
            except OSError as exc:
                log.warning("The sim's LocalTC panel has no port %d (%s): it shows nothing", controller.cfg.ui.panel_port, exc)
                panel = None
        stopped = asyncio.Event()
        stop["set"] = lambda: loop.call_soon_threadsafe(stopped.set)
        ready.set()
        log.info("LocalTC app at %s", server.url)
        try:
            await stopped.wait()
        finally:
            await controller.shutdown()
            await server.close()
            if panel is not None:
                await panel.close()

    thread = threading.Thread(target=lambda: asyncio.run(serve()), name="localtc-app", daemon=True)
    thread.start()
    if not ready.wait(timeout=20):
        print("LocalTC couldn't start its window server")
        return 1
    url = box["url"]
    window = not browser and controller.cfg.ui.window and open_page

    def quit_app() -> None:
        """Close LocalTC from the page (to install an update): the window if there is one, then the server."""
        try:
            import webview

            for w in list(webview.windows):
                w.destroy()
        except Exception as exc:  # no pywebview (browser mode): stopping the server is enough
            log.debug("No window to close: %s", exc)
        if "set" in stop:
            stop["set"]()

    controller.updates.quit = quit_app
    def on_top(value: bool) -> None:
        import webview

        for w in list(webview.windows):
            w.on_top = value

    controller.window_on_top = on_top

    def show() -> None:
        """Another launch of LocalTC: this window to the front instead."""
        if not window:
            if open_page:
                webbrowser.open(url)
            return
        import webview

        for w in list(webview.windows):
            w.restore()
            w.show()
            w.on_top = True
            w.on_top = controller.cfg.ui.on_top == "always"

    controller.window_show = show

    def popout(query: str, name: str) -> bool:
        """A view in a window of its own, beside the main one (ATC and the Live Map both in sight on the taxi):
        ``query`` "view=map&lat=...". False without the app's window (the browser: the page opens one itself)."""
        if not window:
            return False
        import webview

        w = webview.create_window(f"LocalTC - {name}", f"{url.rstrip('/')}/?{query}", width=POPOUT_SIZE[0],
                                  height=POPOUT_SIZE[1], min_size=POPOUT_MIN, background_color="#1b1e22",
                                  on_top=controller.cfg.ui.on_top == "always")
        w.events.shown += lambda: _set_icon(w)
        return True

    controller.window_popout = popout
    finished = threading.Event()

    def finish() -> None:
        """The flight ended and saved, the sim given back what LocalTC holds, an update handed over. Once."""
        if finished.is_set():
            return
        finished.set()
        if "set" in stop:
            stop["set"]()
        thread.join(timeout=20)
        controller.updates.on_exit()

    awake = _stay_awake()
    if window:
        _before_quit(finish)
    try:
        if window and _open_window(url, on_top=controller.cfg.ui.on_top == "always"):
            pass  # returns when the window is closed
        else:
            print(f"LocalTC is running at {url}  (Ctrl-C to quit)")
            if open_page:
                webbrowser.open(url)
            while thread.is_alive():
                thread.join(timeout=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        finish()
        del awake
    return 0


def _stay_awake() -> object | None:
    """macOS slows down an app whose window is covered (App Nap), and LocalTC's is, by the sim: ATC's timing, the radios
    and the companion app would lag. Told that LocalTC is at work, it doesn't. The Mac may still go to sleep by itself."""
    if sys.platform != "darwin":
        return None
    try:
        from Foundation import NSActivityUserInitiatedAllowingIdleSystemSleep, NSProcessInfo

        return NSProcessInfo.processInfo().beginActivityWithOptions_reason_(
            NSActivityUserInitiatedAllowingIdleSystemSleep, "ATC for the flight")
    except Exception as exc:  # no pywebview, so no PyObjC
        log.debug("App Nap isn't held off: %s", exc)
        return None


def _before_quit(finish: Callable[[], None]) -> None:
    """macOS ends the process itself on Cmd-Q, Quit in the Dock or logging out, with nothing after ``webview.start`` run:
    the flight wasn't saved and X-Plane's radios stayed LocalTC's. It says so first, and ``finish`` runs then."""
    if sys.platform != "darwin":
        return
    try:
        from AppKit import NSApplicationWillTerminateNotification
        from Foundation import NSNotificationCenter

        NSNotificationCenter.defaultCenter().addObserverForName_object_queue_usingBlock_(
            NSApplicationWillTerminateNotification, None, None, lambda _: finish())
    except Exception as exc:  # no pywebview, so no PyObjC: the browser, ended with Ctrl-C
        log.debug("Quitting isn't watched for: %s", exc)


def _open_window(url: str, *, on_top: bool = False) -> bool:
    """A native window (pywebview). False when there's none to be had; the browser is used instead."""
    try:
        import webview
    except ImportError:
        log.info("pywebview isn't installed: opening LocalTC in the browser")
        return False
    _own_app_identity()
    try:
        window = webview.create_window("LocalTC", url, width=WINDOW_SIZE[0], height=WINDOW_SIZE[1], min_size=WINDOW_MIN,
                                       background_color="#1b1e22", on_top=on_top)
        window.events.shown += lambda: _set_icon(window)
        # The views popped out of it close with it: LocalTC ends when its own window does, not when the last is closed.

        def close_popouts() -> None:  # (a list handed back was "unhashable" to pywebview, an error at every close)
            for w in list(webview.windows):
                if w is not window:
                    w.destroy()

        window.events.closed += close_popouts
        webview.start(icon=str(ICON if sys.platform == "win32" else ICON.with_suffix(".png")))
        return True
    except Exception as exc:  # no WebView2 runtime, no GUI
        log.warning("No app window (%s): opening LocalTC in the browser", exc)
        return False


ICON = Path(__file__).with_name("static") / "localtc.ico"
APP_ID = "LocalTC.App"


def _own_app_identity() -> None:
    """On Windows the window belongs to pythonw.exe: the taskbar showed Python's name and icon, grouped with any other
    Python program. Its own app id makes it a window of its own, with its own icon (``_set_icon``) and title."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception as exc:  # noqa: BLE001 - cosmetic
        log.debug("No app id: %s", exc)


def _set_icon(window) -> None:
    """The LocalTC icon on the window and the taskbar (WinForms takes the running exe's: Python's)."""
    if sys.platform != "win32" or not ICON.exists():
        return
    try:
        from System import Action  # pythonnet, which pywebview's WinForms backend runs on
        from System.Drawing import Icon

        form = window.native
        form.Invoke(Action(lambda: setattr(form, "Icon", Icon(str(ICON)))))
    except Exception as exc:  # noqa: BLE001 - cosmetic
        log.debug("Couldn't set the window icon: %s", exc)


def main() -> int:
    """The windowed launcher (``localtc-app``, no console). The process ends when the window is closed: a thread
    still going (a flight that wouldn't stop) kept LocalTC on the radio with its window gone."""
    from localtc.console import log_dir, setup_logging
    from localtc.folders import bring_over

    for name in ("stdout", "stderr"):
        if getattr(sys, name) is None:  # started without a console (pythonw)
            setattr(sys, name, open(os.devnull, "w"))
    use_project_folder()
    bring_over()
    setup_logging(quiet_console=True, log_file=log_dir() / "localtc.log")
    code = run_app()
    logging.shutdown()
    os._exit(code)


def use_project_folder() -> None:
    """Work in the LocalTC folder (config/, recordings/) even when started from somewhere else."""
    from localtc.folders import data_dir, mac_app

    root = Path(__file__).resolve().parents[3]
    if mac_app() is not None:  # in the signed app nothing can be written: the recordings go beside the logbook
        os.environ.setdefault("LOCALTC_CONFIG", str(root / "config" / "localtc.toml"))
        data_dir().mkdir(parents=True, exist_ok=True)
        os.chdir(data_dir())
        return
    if not Path("config/localtc.toml").is_file() and (root / "config" / "localtc.toml").is_file():
        os.chdir(root)
