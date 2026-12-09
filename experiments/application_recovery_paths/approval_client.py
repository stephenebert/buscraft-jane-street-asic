# SPDX-License-Identifier: Apache-2.0
"""Separate approval channel; deliberate process exit after declared count."""
import argparse,json,socket
p=argparse.ArgumentParser();p.add_argument('--fd',type=int,required=True);p.add_argument('--offsets',required=True);a=p.parse_args()
s=socket.socket(fileno=a.fd);f=s.makefile('rwb',buffering=0)
for stage,offset in enumerate(json.loads(a.offsets),1):
    request=json.loads(f.readline())
    if request != {'stage':stage}:raise ValueError('approval request differs')
    f.write((json.dumps({'stage':stage,'offset_us':offset})+'\n').encode())
f.close();s.close()
