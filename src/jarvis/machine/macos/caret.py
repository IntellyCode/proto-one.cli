from jarvis.machine.macos.clipboard import Clipboard
from jarvis.machine.macos.text_typer import TextTyper


def caret() -> tuple[Clipboard, TextTyper]:
    """The Mac's clipboard and the typer that pastes through it; a process builds one pair."""
    import AppKit
    import ApplicationServices
    import Quartz

    clipboard = Clipboard(AppKit.NSPasteboard.generalPasteboard())
    return clipboard, TextTyper(ApplicationServices, AppKit, Quartz, clipboard)
