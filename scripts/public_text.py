# SPDX-License-Identifier: Apache-2.0
"""Conservative metadata checks for public summaries and hardware test labels."""
import re

IDENTIFIER = re.compile(
    r'(?<![\w.])(?:[\w+.-]+@(?:[\w-]+\.)+[\w-]+)'
    r'|(?<![\da-f])(?:[\da-f]{2}[:-]){5}[\da-f]{2}(?![\da-f])'
    r'|(?:/home/|/Users/|[a-z]:[\\/]Users[\\/])'
    r'|(?:\b(?:serial[-_ ]?(?:number|no)?|s/n|sn|hostname|host[-_ ]?name|machine[-_ ]?id)'
    r'|序列号|主机名)\s*[:=：]\s*\S'
    r'|(?:^|[^\w])(?:[\w-]+\.)+(?:local|lan|internal)(?:\b|$)'
    r'|(?:^|[^a-z0-9])(?:sn|serial)[-_]?[a-z0-9]{8,}(?:$|[^a-z0-9])',
    re.IGNORECASE,
)


def contains_identifier(value):
    return bool(IDENTIFIER.search(value))
