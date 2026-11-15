"""AVFAudio framework access for voice processing.

Import loads `AVFAudio.framework` into a module namespace and registers the block signatures of
`installTapOnBus:bufferSize:format:block:` and `scheduleBuffer:completionHandler:`, so each
selector takes a Python callable. It also marks the trailing `NSError**` of
`startAndReturnError:` and `setVoiceProcessingEnabled:error:` as an out-parameter, so each call
returns `(ok, error)`.
"""

import ctypes
from ctypes import POINTER, c_float
from typing import Any

import numpy as np
import objc

_NAMESPACE: dict[str, Any] = {}
objc.loadBundle(
    "AVFAudio", _NAMESPACE, bundle_path="/System/Library/Frameworks/AVFAudio.framework"
)

AVAudioEngine = _NAMESPACE["AVAudioEngine"]
AVAudioPlayerNode = _NAMESPACE["AVAudioPlayerNode"]
AVAudioFormat = _NAMESPACE["AVAudioFormat"]
AVAudioPCMBuffer = _NAMESPACE["AVAudioPCMBuffer"]

objc.registerMetaDataForSelector(
    b"AVAudioNode",
    b"installTapOnBus:bufferSize:format:block:",
    {
        "arguments": {
            5: {
                "callable": {
                    "retval": {"type": b"v"},
                    "arguments": {
                        0: {"type": b"^v"},
                        1: {"type": b"@"},
                        2: {"type": b"@"},
                    },
                }
            }
        }
    },
)
objc.registerMetaDataForSelector(
    b"AVAudioPlayerNode",
    b"scheduleBuffer:completionHandler:",
    {
        "arguments": {
            3: {
                "callable": {
                    "retval": {"type": b"v"},
                    "arguments": {0: {"type": b"^v"}},
                }
            }
        }
    },
)
objc.registerMetaDataForSelector(
    b"AVAudioEngine",
    b"startAndReturnError:",
    {"arguments": {2: {"type_modifier": b"o"}}},
)
objc.registerMetaDataForSelector(
    b"AVAudioIONode",
    b"setVoiceProcessingEnabled:error:",
    {"arguments": {3: {"type_modifier": b"o"}}},
)
objc.registerMetaDataForSelector(
    b"AVAudioInputNode",
    b"setVoiceProcessingEnabled:error:",
    {"arguments": {3: {"type_modifier": b"o"}}},
)


def channel(buffer: Any) -> np.ndarray:
    """Returns channel 0 of `buffer` as a writable float32 view of its frames.

    Args:
        buffer: An `AVAudioPCMBuffer`.

    Returns:
        The samples of channel 0 at the buffer's frame length.
    """
    pointer = buffer.floatChannelData()
    values = ctypes.cast(pointer.pointerAsInteger, POINTER(POINTER(c_float)))[0]
    return np.ctypeslib.as_array(values, (buffer.frameLength(),))
