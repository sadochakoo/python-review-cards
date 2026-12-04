"""Typo alias: `datatime` → stdlib `datetime`.

课件代码应写 `from datetime import datetime`。
兼容误写成 `from datatime import datatime` 的情况。
"""

from datetime import *  # noqa: F403
from datetime import datetime as datatime
from datetime import datetime
