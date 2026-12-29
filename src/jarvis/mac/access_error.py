AX_ACCESS = (
    "Accessibility is off for the terminal app that runs the assistant; the owner turns it on in "
    "System Settings, Privacy & Security, Accessibility."
)


class AccessError(RuntimeError):
    """An app or framework that refused access; the message names the grant to give."""
