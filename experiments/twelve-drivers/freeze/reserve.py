from pathlib import Path
from time import time
from datetime import datetime,timezone
t=int(time()); rnd=(t-1692803367)//3+31
Path('freeze/round.txt').open('x').write(str(rnd)+'\n')
Path('freeze/reservation.txt').open('x').write(str(t)+'\n')
print('Reserved',rnd,datetime.fromtimestamp(t,timezone.utc),'due',datetime.fromtimestamp((rnd-1)*3+1692803367,timezone.utc))
