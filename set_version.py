import re, os
p = "desktop_hub.py"
s = open(p, encoding="utf-8").read()
s = re.sub(r'VERSION = ".*?"', 'VERSION = "' + os.environ["TAG"] + '"', s, count=1)
open(p, "w", encoding="utf-8").write(s)
