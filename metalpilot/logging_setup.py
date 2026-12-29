import json,logging
from datetime import datetime,timezone
from pathlib import Path
class Formatter(logging.Formatter):
 def format(self,r):
  d={'timestamp':datetime.now(timezone.utc).isoformat(),'level':r.levelname,'logger':r.name,'message':r.getMessage()}
  if r.exc_info:d['exception']=self.formatException(r.exc_info)
  return json.dumps(d)
def configure(path:Path,level='INFO'):
 path.parent.mkdir(parents=True,exist_ok=True); h=logging.FileHandler(path,encoding='utf-8'); h.setFormatter(Formatter()); root=logging.getLogger(); root.handlers.clear(); root.addHandler(h); root.setLevel(getattr(logging,level.upper(),logging.INFO))
