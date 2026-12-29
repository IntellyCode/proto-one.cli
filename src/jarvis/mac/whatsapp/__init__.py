"""WhatsApp: chats, messages, files and calls through its desktop window."""

from jarvis.mac.app import App
from jarvis.mac.context import MacContext
from jarvis.tools import Tool

NAME = "WhatsApp"
BUNDLE = "net.whatsapp.WhatsApp"


def _tools(context: MacContext) -> list[Tool]:
    import AppKit
    import ApplicationServices
    import Quartz

    from jarvis.mac.whatsapp.whatsapp_app import WhatsAppApp
    from jarvis.mac.whatsapp.whatsapp_tools import WhatsAppTools

    window = WhatsAppApp(ApplicationServices, AppKit, Quartz, context.clipboard)
    return WhatsAppTools(window, context.keeper, context.approval, context.readable).tools()


WHATSAPP = App(
    switch="whatsapp",
    line="WhatsApp: find and open chats, read and scroll them, send messages and files, "
    "start calls.",
    look_line="WhatsApp: find and open chats, read and scroll them.",
    tools=_tools,
    automation=(NAME,),
    windows={NAME: BUNDLE},
)
